# Transcend Lab

The web application runs the same UCIR compiler as the CLI in a Vercel container.
Only the eight application, smoke test and build files are deployment inputs. During the build,
Git loads public compiler sources and public examples at pinned commits and checks
the Git tree IDs. Rust, Node, TypeScript, PHP, PhpParser and XML validation are built
into the image. No merchant extension is part of the image.

## Deployment

Use this directory as the project root and the Vercel container framework. Enable
Vercel Authentication **for all deployments** before enabling any provider or
uploading packages. The app relies on that access boundary and has no separate
user database. Anyone allowed through it can spend the configured API budget.
Set `PORT=8080`. Set `OPENAI_API_KEY` as a sensitive production variable and
redeploy. Override the default model via `ZX_OPENAI_MODEL` if needed. Do not put
secrets, actual uploads or release folders in this directory.

To build locally from this directory run `docker build -f Dockerfile.vercel -t transcend-lab .`.
Start the offline application with
`docker run --rm -p 127.0.0.1:8080:8080 transcend-lab`.
For the repository test suite install the [compiler dependencies](../CONVERT.md)
and run `python3 -m unittest discover -s tests -p test_transcend_lab.py` from the root.

## One transaction across platforms

[Open the protected demo](https://transcend-lab.vercel.app/?demo=all). The direct link
starts a static compilation. Select **Bestellung simulieren** to run all four packages
in Rust. Use 30 and 45 euros to compare the fee. Select a past date or enable
**ERP Ausfall simulieren** to inspect an abort. No real order or request leaves the VM.
The two example service replies are synthetic. Download a transaction from the result.
Use the [application guide](../APPLICATION.md) to replay it on a local build.

Select **Transaktion bearbeiten** for a custom event, a public procedure or a sequence
of both. A configuration preview can copy editable fields into the transaction. Only
clicking a test sends those draft values to the Lab. Do not enter credentials.
A suspended external call can accept a JSON reply or use **Als Dienst zuordnen**.
Choose an export of another extension, check the argument pointers and compile the
connections. This creates a fresh static release, drops previous replies and restores
the transaction for another run. Check the release digest and download before leaving.
Bindings are explicit. Matching names alone cannot determine equivalent behavior.

**Eigenen Test mit OpenAI entwickeln** uses a separate budget of at most three calls.
The server sends a filtered catalogue and a fixed synthetic date. It reports target IDs
and execution status on retries. The proposal is limited to eight steps. The model
receives no transaction editor values, source bodies, host replies or VM outputs from
this feature. Identifiers themselves may be confidential. The model may abstain.
The planner cannot add routes, execute guest code or approve a deployment.

## Testing

Select **Alle Plattformen** to compile a Shopware app, Shopware plugin, Magento 2
module and WooCommerce extension together. The release includes the two foreign
modules as a joint Shopware bridge alongside the individual alternatives. The
read-only endpoint `GET /api/example?demo=all` returns the static report without
the archive. You can also upload up to six ZIP, PHP and UCIR files.
Select standard compilation, metadata discovery or agentic translation. The latter
can propose eligible decisions from masked PHP methods and test them in Rust. It
also runs feature discovery within the remaining budget. Model metadata and masked
bodies can contain sensitive business information. Read [OpenAI data flow](../OPENAI.md).
The budget is four HTTP attempts per compilation including retries, shared by all
inputs. Use a provider spending limit as well.

The results list callable value procedures, hybrid PHP bindings, native dependencies,
features and warnings. Invoke public value methods with JSON arguments. When the
compiler produces portable rules, edit the synthetic cart and run it through the
Rust interpreter. Monetary inputs are integer cents per row. The browser shows
a comparison surface. It never installs an extension or performs a checkout.

Downloads include the original source, UCIR, diagnostics, optional Shopware targets,
and any linked plan. Keep them private. Inputs and outputs are processed in temporary
directories. Only built-in public examples may be cached in worker memory. Use the
local CLI for larger archives, hosted workers, signing and full release verification.

| Boundary | Web limit |
| --- | --- |
| Compressed inputs | 32 MiB combined via WebSocket above 2.6 MB |
| Decompressed archives | 96 MiB combined, 12000 members per archive |
| Download | 128 MiB before transport encoding |
| Method list | Search the complete list. Show 100 matches at a time. |
| Interface | First 100 fields, 100 screens and 100 events. Complete files in the release. |
| Replay | 64 steps, 160 KB for browser imports. Use the CLI for larger sessions. |

## Admin and storefront

In **Alle Plattformen**, expand **Oberfläche** in the Shopware app section.
Select the brands template. Change the names in `brands`, choose a translation
and click **Ansicht in Rust erzeugen**. The VM evaluates a loop with your data.
The original page layout, CSS and remote links are outside this preview. Up to
24 fragments with small input models are selectable in the browser.

On uploaded extensions with a pending pure dependency, provide a test answer.
After a successful run, use **als Testfall erfassen** to retain it in the tab.
Repeat with distinct inputs and designate at least two blind tests. The
[OpenAI specialization workflow](../OPENAI.md#specialize-an-import) checks
the full transactions before enabling a candidate download. Changing the release
or closing the tab clears the recordings.

In **Alle Plattformen** open **SwagCompleteApp** and **Oberfläche**.
Select **click auslösen** twice. A regenerated Rust procedure toggles
the projected class state and returns it to the preview on each call.
The preview can also display controls, template counts and screen registrations
from other packages. The controls are local samples. No configuration is committed
to a shop. Fields identified as sensitive are disabled. Keep secrets out of test
data. The lab never executes the uploaded JavaScript or renders its markup as HTML.

## Replay and learning

In the WooCommerce example open the public handling procedure and run it. Rust
asks for the subtotal. Reply with 44 and inspect the next call for a 2.50 fee.
Reply with null, then save the completed scenario. Start again with 45 to
see the other path. The lab records ordered answers and replay checks them
against the exact arguments. No shop calls or payments occur. Keep JSON files
private. To replay locally run the following command from the repository root.

```sh
python3 -m zx replay examples/ucir/guarded-fee guarded-fee-session.json
```

Try [a successful order export](../examples/ucir/erp-success.json) and
[a service failure](../examples/ucir/erp-failure.json). Download each raw JSON
file, compile **Shopware Plugin** and select **Gespeicherten Test prüfen**.
Both sessions construct the client and reuse its timeout and service handles.
The successful path records the sync time. The failed transport stops after
the second call. All network and time responses are test data.

```sh
python3 -m zx replay examples/SwagExamplePlugin.roundtrip.zip examples/ucir/erp-success.json examples/ucir/erp-failure.json
```

On a method with a receiver, supply sample values for the listed fields under
`this`. Use **Zustand übernehmen** after a result, select another method of
that class and repeat. Export the session, then use **Gespeicherten Test prüfen**
on the same source to check all results in Rust. Each session stores one receiver
per file and class. **Neue Sitzung** clears this state. For a service import,
the answer type selector can simulate a rejected call with an exception.
Even a method without parameters can need a configured object.

**Verhalten aus Beispielen übersetzen** starts a separate job on request.
It accepts observed JSON inputs and results even if the package language has
no parser. Use integer cents in the prefilled fee example. Public examples
send masked strings and field names, visible numbers and structure to OpenAI
with a budget of three requests. Blind examples are evaluated only in Rust.
The report and inferred module have separate downloads. The result remains
a hypothesis tied to the source digest. It does not replace existing code.
Replaying a simulated shop response is a test of a particular path and cannot
establish that a production service would respond in the same way.

Large files travel over a same-origin WebSocket with 256 KiB frames and a SHA256
check on the resulting archive. Upload and download share a single connection.
No shared object store is needed. The container build tests the HTTP compiler,
the socket round trip and the generated app protocol on loopback. Proxy support,
network timeouts and compiler memory still limit what can complete online.

## Security model

No uploaded PHP, JavaScript, Composer hooks or npm scripts are launched. Parser
and Rust subprocesses do not receive the OpenAI key. The server regenerates
method instructions for invocation and accepts only declarative cart operations.
A valid account, package provenance, isolated integration tests and a review of
the generated code are still required before deploying it to a shop. Do not
expose this application as an anonymous public upload service.
