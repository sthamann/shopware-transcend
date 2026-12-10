"""The local lab: a Shopware shop and a host container in Docker, as the tests of this repository use them.

    ZX_SHOP_CONTAINER   the shop's container            (zx-shop)
    ZX_HOST_CONTAINER   the container that runs hosts   (zx-capsule)
    ZX_SHOP_URL         the shop from this machine      (http://localhost:8180)
    ZX_SHOP_HOST        Host header the shop answers    (localhost)

`install` does what the README's "From a plugin to a running app" does by hand: `zx host` writes the host
and the app, the host goes into the host container with its own database and port, the app into the
shop's custom/apps, and the shop installs and activates it. A Shopware app (or a port of another
platform's surfaces) has no host: it is installed as it is. Every step is a line for the caller.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Lab(object):
    def __init__(self):
        self.shop = os.environ.get("ZX_SHOP_CONTAINER", "zx-shop")
        self.host = os.environ.get("ZX_HOST_CONTAINER", "zx-capsule")
        self.url = os.environ.get("ZX_SHOP_URL", "http://localhost:8180").rstrip("/")
        self.host_header = os.environ.get("ZX_SHOP_HOST", "localhost")
        self.www = "/var/www/html"
        self._key = None
        # seconds a host's workers serve without a request before they end (0: they stay); the next request links again
        self.idle = int(os.environ.get("ZX_LAB_IDLE", "0") or 0)

    # -- docker -----------------------------------------------------------------
    def run(self, args, timeout=120, check=False):
        try:
            p = subprocess.run(args, capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            if check:
                raise RuntimeError("%s: %s" % (" ".join(args[:4]), e))
            return 124, "", str(e)
        out = p.stdout.decode("utf-8", "replace")
        err = "\n".join(l for l in p.stderr.decode("utf-8", "replace").splitlines() if "nvm" not in l and "insecure" not in l)
        if check and p.returncode:
            raise RuntimeError("%s failed: %s" % (" ".join(args[:4]), (err or out)[-400:]))
        return p.returncode, out, err

    def sh(self, container, script, timeout=120, check=False, user=None, env=None):
        args = ["docker", "exec"] + (["-u", user] if user else [])
        for k, v in (env or {}).items():
            args += ["-e", "%s=%s" % (k, v)]
        return self.run(args + [container, "bash", "-c", script], timeout, check)

    def status(self):
        code, out, _ = self.run(["docker", "ps", "--format", "{{.Names}}\t{{.Status}}"], timeout=10)
        if code:
            return {"docker": False, "shop": None, "host": None}
        rows = dict(l.split("\t", 1) for l in out.splitlines() if "\t" in l)
        return {"docker": True, "shop": rows.get(self.shop), "host": rows.get(self.host), "url": self.url}

    def access_key(self):
        if self._key is None:
            _, out, _ = self.sh(self.shop, "mysql -uroot -proot -h127.0.0.1 shopware -N -e \"SELECT s.access_key FROM sales_channel s "
                                           "JOIN sales_channel_domain d ON d.sales_channel_id = s.id WHERE d.url = 'http://%s' LIMIT 1\" 2>/dev/null"
                                % self.host_header, timeout=30)
            self._key = out.strip() or None
        return self._key

    def apps(self):
        _, out, _ = self.sh(self.shop, "cd %s && php bin/console app:list 2>/dev/null" % self.www, timeout=60)
        rows = []
        for line in out.splitlines():
            m = re.match(r"\s+(\w+)\s{2,}(.+?)\s{2,}(\S+)\s{2,}(.+?)\s{2,}(Yes|No)\s*$", line)
            if m and m.group(1) != "App":
                rows.append({"name": m.group(1), "label": m.group(2), "version": m.group(3), "active": m.group(5) == "Yes"})
        return rows

    def set_active(self, app, on):
        code, out, err = self.sh(self.shop, "cd %s && php bin/console %s %s -q && php bin/console cache:clear -q" % (
            self.www, "app:activate" if on else "app:deactivate", app), timeout=180)
        return code == 0

    def used_ports(self):
        _, out, _ = self.sh(self.host, "ps -eo args | grep -o 'serve 0.0.0.0:[0-9]*' | sort -u", timeout=20)
        return {int(p) for p in re.findall(r":(\d+)", out)}

    def hosts(self):
        """name -> port of the hosts running in the host container."""
        _, out, _ = self.sh(self.host, "for d in /hosts/*/; do n=$(basename $d); p=$(grep -o '\"url\": *\"[^\"]*' $d/host.json 2>/dev/null | grep -o '[0-9]*$'); echo \"$n $p\"; done", timeout=20)
        return {a: int(b) for a, b in (l.split() for l in out.splitlines() if len(l.split()) == 2)}

    # -- the bus log of the shop: every call of a hook, with its time and bytes ------------
    BUS_LOG = "/var/www/html/var/log/zx-bus.jsonl"

    def bus_offset(self):
        _, out, _ = self.sh(self.shop, "wc -l < %s 2>/dev/null || echo 0" % self.BUS_LOG, timeout=15)
        try:
            return int(out.strip() or 0)
        except ValueError:
            return 0

    def bus_since(self, offset):
        """-> (new offset, records written after `offset`)."""
        _, out, _ = self.sh(self.shop, "tail -n +%d %s 2>/dev/null" % (offset + 1, self.BUS_LOG), timeout=15)
        recs = []
        for line in out.splitlines():
            try:
                recs.append(json.loads(line))
            except ValueError:
                continue
        return offset + len(out.splitlines()), recs

    # -- install ------------------------------------------------------------------
    def install(self, source, work, log, kind=None, port=None, files=None, name=None):
        """Build and install `source` (a plugin, an extension of another platform, or an app). `files`/`name`:
        an app package already made (a port), installed as it is. log(str) gets every step."""
        st = self.status()
        if not st["docker"] or not st["shop"]:
            raise RuntimeError("the shop container %s is not running" % self.shop)
        os.makedirs(work, exist_ok=True)
        if files is not None:
            return self._install_app(name, files, log)
        if kind in ("shopware-app",):
            from .source import load
            n, f, _ = load(source)
            return self._install_app(n, f, log)
        if not st["host"]:
            raise RuntimeError("the host container %s is not running" % self.host)
        used = self.used_ports()
        hosts = self.hosts()
        out = os.path.join(work, "host")
        shutil.rmtree(out, ignore_errors=True)
        log("zx host: the plugin's PHP unchanged, the runtime that links it, the app with its bus hooks")
        # the port: the one the host had, else the next free one
        probe_port = port or 8040
        taken = used | set(hosts.values())     # running, or the address another host's app was given (a stopped host keeps it)
        while probe_port in taken and not port:
            probe_port += 1
        url = "http://%s:%d" % (self.host, probe_port)
        code, o, e = self.run([sys.executable, "-m", "zx", "host", source, "-o", out, "--url", url, "--dev-secret", "zxdevsecret"],
                              timeout=900)
        for line in (o + e).splitlines()[-14:]:
            log("  " + line)
        if code:
            raise RuntimeError("zx host failed")
        built = [d for d in os.listdir(out) if d.endswith(".host")]
        name = built[0][:-5]
        if name in hosts and hosts[name] != probe_port and not port and \
                hosts[name] not in {p for n, p in hosts.items() if n != name}:
            # it runs already on a port of its own: build again for that one, so the app keeps its address
            return self.install(source, work, log, kind, hosts[name])
        db = "zx_" + re.sub(r"[^a-z0-9]", "_", name.lower())
        log("host container: /hosts/%s on port %d, database %s" % (name, probe_port, db))
        self.sh(self.host, "pkill -f 'serv[e] 0.0.0.0:%d' || true; mkdir -p /keep; [ -d /hosts/%s/var ] && rm -rf /keep/%s && mv /hosts/%s/var /keep/%s; rm -rf /hosts/%s; true"
                % (probe_port, name, name, name, name, name), user="root", timeout=60)
        self.run(["docker", "cp", os.path.join(out, name + ".host"), "%s:/hosts/%s" % (self.host, name)], timeout=300, check=True)
        self.sh(self.host, "[ -d /keep/%s ] && rm -rf /hosts/%s/var && cp -r /keep/%s /hosts/%s/var; chown -R www-data /hosts; true" % (name, name, name, name),
                user="root", timeout=120)
        vendor = "/var/www/html/vendor/autoload.php"
        extra = self._extra_packages(source)
        if extra:
            log("composer: the plugin's own packages (%s)" % ", ".join(extra))
            self.sh(self.host, "mkdir -p /deps/%s && cd /deps/%s && [ -f vendor/autoload.php ] || (echo '{}' > composer.json && COMPOSER_ALLOW_SUPERUSER=1 composer require -q --no-interaction --ignore-platform-reqs %s)"
                    % (name, name, " ".join("'%s'" % x for x in extra)), user="root", timeout=600)
            vendor += ":/deps/%s/vendor/autoload.php" % name
        env = {"ZX_SHOP_URL_MAP": "http://%s=http://%s" % (self.host_header, self.shop), "ZX_VENDOR": vendor, "APP_URL": url,
               "ZX_DATABASE_URL": "mysql://root:root@127.0.0.1:3306/%s" % db}
        if self.idle:
            env["ZX_IDLE"] = str(self.idle)
        code, o, e = self.sh(self.host, "cd /hosts/%s && php -d memory_limit=1G runtime/bin/zx link 2>&1 | tail -6" % name, env=env, timeout=600)
        for line in o.splitlines():
            log("  link: " + line)
        args = ["docker", "exec", "-d"] + sum((["-e", "%s=%s" % kv] for kv in env.items()), []) + [
            self.host, "bash", "-c", "cd /hosts/%s && php -d memory_limit=1G runtime/bin/zx serve 0.0.0.0:%d >> /hosts/%s/serve.log 2>&1" % (name, probe_port, name)]
        self.run(args, timeout=30, check=True)
        log("host serving on %s" % url)
        from .source import load
        n, f, _ = load(os.path.join(out, name + ".host-app"))
        result = self._install_app(name, f, log)
        result.update({"host": url, "port": probe_port})
        return result

    def _extra_packages(self, source):
        try:
            # the plugin as zx host builds it: a WooCommerce extension or a Magento module is its bridge, whose
            # composer.json asks for nothing (the module's own composer.json names Magento's packages, which the
            # runtime stands in for: they are not installed)
            import contextlib
            import io
            from .cli import _load
            with contextlib.redirect_stdout(io.StringIO()):
                _, f, _ = _load(source)
            req = json.loads(f.get("composer.json", b"{}")).get("require", {})
        except Exception:
            return []
        return ["%s:%s" % (k, v) for k, v in req.items() if not k.startswith(("shopware/", "php", "ext-", "composer/"))]

    def _install_app(self, name, files, log):
        tmp = tempfile.mkdtemp(prefix="zx-app-")
        try:
            for path, data in files.items():
                full = os.path.join(tmp, name, path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as fh:
                    fh.write(data)
            log("shop: custom/apps/%s (%d files)" % (name, len(files)))
            self.sh(self.shop, "rm -rf %s/custom/apps/%s" % (self.www, name), user="root", timeout=60)
            self.run(["docker", "cp", os.path.join(tmp, name), "%s:%s/custom/apps/%s" % (self.shop, self.www, name)], timeout=120, check=True)
            self.sh(self.shop, "chown -R www-data:www-data %s/custom/apps/%s" % (self.www, name), user="root", timeout=60)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        code, o, e = self.sh(self.shop, "cd %s && (php bin/console app:list 2>/dev/null | grep -q ' %s ' && php bin/console app:refresh --no-interaction -f -q %s "
                                        "|| php bin/console app:install --activate --no-interaction --force %s 2>&1 | tail -5) && php bin/console cache:clear -q"
                             % (self.www, name, name, name), timeout=600)
        for line in (o + e).splitlines():
            if line.strip():
                log("  " + line.strip())
        ok = any(a["name"] == name and a["active"] for a in self.apps())
        log("installed and active" if ok else "the shop does not list %s as active" % name)
        return {"app": name, "active": ok}
