# Transcend Lab

The web application runs the same UCIR compiler as the CLI in a Vercel container.
Only the seven application and build files are deployment inputs. During the build,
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

## Testing

Choose a built-in Shopware extension or upload up to six ZIP, PHP and UCIR files.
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
| Compressed inputs | 2,900,000 bytes combined |
| Decompressed archives | 16 MiB combined, 2500 members per archive |
| Download | 2,950,000 bytes before transport encoding |
| Method list | 500 per extension in the UI, whole module in the download |

## Security model

No uploaded PHP, JavaScript, Composer hooks or npm scripts are launched. Parser
and Rust subprocesses do not receive the OpenAI key. The server regenerates
method instructions for invocation and accepts only declarative cart operations.
A valid account, package provenance, isolated integration tests and a review of
the generated code are still required before deploying it to a shop. Do not
expose this application as an anonymous public upload service.
