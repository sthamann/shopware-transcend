#!/usr/bin/env bash
# Build a plugin's JavaScript with Shopware's own build, without installing the plugin anywhere.
#
#   build_plugin_js.sh <shopware-root> <plugin-dir>
#
# <shopware-root> is a Shopware project of the shop's version with Node (a development container
# will do). <plugin-dir> is the plugin as ZX reads it. What Shopware's build would write for an
# installed plugin is written into the plugin's own folders:
#
#   <resources>/public/administration/           the administration bundle; the PHP host serves it
#   <resources>/app/storefront/dist/storefront/  the storefront file; the app carries it
#
# Run `zx host` after it: it carries both. A plugin from the store has them already.
set -euo pipefail

SW="$(cd "${1:?usage: build_plugin_js.sh <shopware-root> <plugin-dir>}" && pwd)"
PLUGIN="$(cd "${2:?usage: build_plugin_js.sh <shopware-root> <plugin-dir>}" && pwd)"

for root in "$SW/vendor/shopware/platform/src" "$SW/vendor/shopware"; do
    if [[ -d "$root/Administration" || -d "$root/administration" ]]; then
        ADMIN="$(ls -d "$root"/[Aa]dministration | head -1)"
        STOREFRONT="$(ls -d "$root"/[Ss]torefront | head -1)"
    fi
done
[[ -n "${ADMIN:-}" ]] || { echo "No Shopware administration under $SW/vendor." >&2; exit 1; }

# the plugin's class name is the bundle's name; its folder is where the class file is
CLASS="$(php -r '$c = json_decode(file_get_contents($argv[1] . "/composer.json"), true); echo $c["extra"]["shopware-plugin-class"] ?? "";' "$PLUGIN")"
[[ -n "$CLASS" ]] || { echo "$PLUGIN/composer.json names no shopware-plugin-class." >&2; exit 1; }
NAME="${CLASS##*\\}"
SRC="$(dirname "$(grep -rl --include="$NAME.php" "class $NAME" "$PLUGIN" | grep -v /vendor/ | head -1)")"
RES="$SRC/Resources"
KEBAB="$(echo "$NAME" | sed -E 's/([a-z0-9])([A-Z])/\1-\2/g; s/([A-Z]+)([A-Z][a-z])/\1-\2/g' | tr '[:upper:]' '[:lower:]')"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/var" "$WORK/ext/Resources/app"
export PROJECT_ROOT="$WORK" NPM_CONFIG_FUND=false NPM_CONFIG_AUDIT=false NPM_CONFIG_UPDATE_NOTIFIER=false
export PUPPETEER_SKIP_DOWNLOAD=true PUPPETEER_SKIP_CHROMIUM_DOWNLOAD=true

entry() { ls "$RES/app/$1/src"/main.{ts,js} 2>/dev/null | head -1 | xargs -n1 basename 2>/dev/null || true; }
deps()  { [[ -d "$1/node_modules" ]] || (cd "$1" && npm install --prefer-offline --omit=dev); }

ADMIN_ENTRY="$(entry administration)"
if [[ -n "$ADMIN_ENTRY" ]]; then
    echo "=> administration of $NAME"
    cp -R "$RES/app/administration" "$WORK/ext/Resources/app/administration"
    cat > "$WORK/var/plugins.json" <<EOF
{"$NAME": {"basePath": "ext/", "views": [], "technicalName": "$KEBAB", "isTheme": false,
  "administration": {"path": "Resources/app/administration/src", "entryFilePath": "Resources/app/administration/src/$ADMIN_ENTRY", "webpack": null}}}
EOF
    deps "$ADMIN/Resources/app/administration"
    [[ ! -f "$WORK/ext/Resources/app/administration/package.json" ]] || deps "$WORK/ext/Resources/app/administration"
    (cd "$ADMIN/Resources/app/administration" && ADMIN_ROOT="$ADMIN" SHOPWARE_ADMIN_BUILD_ONLY_EXTENSIONS=1 npm run build)
    rm -rf "$RES/public/administration"
    mkdir -p "$RES/public"
    cp -R "$WORK/ext/Resources/public/administration" "$RES/public/administration"
    echo "   written: ${RES#"$PLUGIN"/}/public/administration"
fi

STOREFRONT_ENTRY="$(entry storefront)"
if [[ -n "$STOREFRONT_ENTRY" ]]; then
    echo "=> storefront of $NAME"
    rm -rf "$WORK/ext/Resources/app/storefront"
    cp -R "$RES/app/storefront" "$WORK/ext/Resources/app/storefront"
    rm -rf "$WORK/ext/Resources/app/storefront/dist"
    cat > "$WORK/var/plugins.json" <<EOF
{"$NAME": {"basePath": "ext/", "views": [], "technicalName": "$KEBAB", "isTheme": false,
  "storefront": {"path": "Resources/app/storefront/src", "entryFilePath": "Resources/app/storefront/src/$STOREFRONT_ENTRY", "webpack": null, "styleFiles": [], "hasComponentAssets": false}}}
EOF
    echo '{}' > "$WORK/var/features.json"
    deps "$STOREFRONT/Resources/app/storefront"
    [[ ! -f "$WORK/ext/Resources/app/storefront/package.json" ]] || deps "$WORK/ext/Resources/app/storefront"
    (cd "$STOREFRONT/Resources/app/storefront" && npm run production)
    rm -rf "$RES/app/storefront/dist"
    cp -R "$WORK/ext/Resources/app/storefront/dist" "$RES/app/storefront/dist"
    echo "   written: ${RES#"$PLUGIN"/}/app/storefront/dist"
fi

[[ -n "$ADMIN_ENTRY$STOREFRONT_ENTRY" ]] || echo "$NAME has no JavaScript to build."
