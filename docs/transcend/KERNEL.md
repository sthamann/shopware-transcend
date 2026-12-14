# Transcend application kernel · draft 2

An application is a typed program that a person, a compiler or a model can produce. The host chooses how to bind it and which transitions to accept. Programs can therefore travel between hosts without taking credentials, permissions or production data with them.

Read the [strategy](../../STRATEGY.md) for the architecture decisions. The [v1 importer and runtime](README.md) remain separate. Always inspect the schema inside the archive before selecting a reader.

## Reproduce the architecture

Run these commands from the repository root. The first test copies only the kernel, the test file and neutral input documents into an empty directory and starts Python in isolated mode with site packages disabled. The second runs a separate Node.js implementation against the same published vectors. The optional third uses an installed MCP Python SDK as a real client.

```sh
python3 tests/test_transcend_kernel.py
python3 tests/test_transcend_interop.py
python3 tools/check_kernel_mcp.py
```

Try an application from a local model. The checked in [signal](../../examples/kernel/signal.json) and [renderer](../../examples/kernel/render.json) are two generated programs. The commands below run offline without any model or application server.

```sh
out=$(mktemp -d)
python3 -S -m transcend build examples/kernel/signal.json -o "$out/signal.tapp"
python3 -S -m transcend slice "$out/signal.tapp" toggle
printf '{}\n' > "$out/input.json"
python3 -S -m transcend preview "$out/signal.tapp" toggle --input "$out/input.json" \
  --policy examples/kernel/signal.policy.json --db "$out/live.db" > "$out/proposal.json"
cat "$out/proposal.json"
```

A trusted operator can inspect the proposal and pass the approved digest explicitly. A digest identifies a proposal. It conveys no authority on its own.

```sh
python3 -S -m transcend commit "$out/signal.tapp" "$out/proposal.json" \
  --policy examples/kernel/signal.policy.json --db "$out/live.db" --approve "$reviewed_digest"
python3 -S -m transcend preview "$out/signal.tapp" inspect --input "$out/input.json" \
  --policy examples/kernel/signal.policy.json --db "$out/live.db"
```

To create a different program from scratch using a model available on a local Ollama server, run the following command. The compiler can return diagnostics for one revision. A valid program still needs behavioral review.

```sh
python3 -S -m transcend generate --ollama qwen3.6:35b -o "$out/generated.tapp" \
  --prompt 'Create a collaboration signal. State enabled starts false and revision starts 0. Action toggle has no inputs, toggles enabled and increments revision. Action inspect has no inputs. Both return a record with enabled and revision. No ports.'
```

## Compose without a host dependency

The [publisher](../../examples/kernel/publisher.json) needs a read capability. A second application can supply its implementation. Use the same output directory as above.

```sh
python3 -S -m transcend build examples/kernel/publisher.json -o "$out/base.tapp"
python3 -S -m transcend build examples/kernel/render.json -o "$out/render.tapp"
python3 -S -m transcend connect "$out/base.tapp" compose "$out/render.tapp" render \
  --namespace source -o "$out/combined.tapp"
python3 -S -m transcend slice "$out/combined.tapp" publish
```

The combined program contains the provider action and its transitive dependencies under a namespace. A read port requires identical input and output types and an implementation free of state writes and emissions. The linker copies initial values, never live provider state. Remaining reads still need bindings. Compare behavior with independent observations before approving a substitution. A matching signature cannot establish equivalent behavior.

## Two agent roles

Launch either command as a stdio server from the repository root. The calling host selects all files. Agent requests contain logical names and versions. The author endpoint has access to initial data and source code of the programs provided to it, so provide only material the author is allowed to see.

```sh
python3 -S -m transcend author "$out/base.tapp" --provider "$out/render.tapp" -o "$out/staged"
python3 -S -m transcend mcp "$out/signal.tapp" --policy examples/kernel/signal.policy.json --db "$out/live.db"
```

| Author operation | Input | Result |
| --- | --- | --- |
| `catalog` | Empty record | Language, base version, contracts, dependencies and staged versions |
| `slice` | Version and action | Only the required symbols including transitive calls |
| `discover` | Version and port | Compatible implementations from operator supplied packages |
| `compose` | Base, port, provider digest, entry and namespace | Staged program with the selected implementation linked into the graph |
| `revise` | Base digest and edits | Staged version, impacted actions, changed dependencies and state shape flag |
| `simulate` | Version, action, input and answers | Isolated preview against initial values with fixture service bindings |

An edit sets one named symbol in `state`, `actions`, `ports` or `assets`. Omit `value` to remove it. Each patch is checked as a whole against its explicit base. New versions are separate files. The author process retains its revision index in memory. Reopen any staged file as a new base in another session.

The runtime endpoint exposes only granted previews. It returns the result, effect names and identifiers, withholding raw state and observation requests. It has no commit tool. A host must resolve external reads using the trusted machine API. The terminal form uses the same projection. An operator must decide what data each permitted action may return.

## Wire semantics for implementers

The reference implementation consists of the [compiler](../../transcend/model.py), [linker](../../transcend/link.py), [machine and local instance](../../transcend/machine.py), [author](../../transcend/author.py) and [surfaces](../../transcend/surface.py).

* A package is a ZIP containing `app.json` and exactly the files referenced by its `assets` map under `blobs/<sha256>`. Assets are opaque byte strings. The Python packer accepts a digest to bytes mapping. The CLI builder accepts asset free source documents. Duplicate JSON members and duplicate archive paths are invalid.
* The root keys are `schema` equal to `transcend.app/2`, `name`, `state`, `actions`, `ports`, `assets`. Identifiers match `[A-Za-z][A-Za-z0-9_]{0,62}`. Types are `bool`, `text`, `int` with absolute value below 2⁵³, and closed nested records. Initial state determines its shape.
* Canonical bytes are compact UTF8 JSON with sorted object keys, no optional spaces, no Unicode normalization and literal non ASCII characters. Arrays preserve order. Use lowercase hexadecimal SHA256 of canonical bytes for identities. The program identity covers the JSON document including asset digests. The binding is the identity of the pair `[programId,policy]`. A policy names one actor, instance, entry action list, read and write lists and a map from ports to service versions.
* Each action has `in`, `out`, `steps`, `return`. Each port has `in`, `out`, `mode`. Inputs are records. A read returns a typed observation. An emit has empty record output. The compiler checks every branch and rejects recursive calls. Authorization covers the union of all transitively reachable reads, writes and ports, including untaken branches. Only entry actions need explicit invocation grants.
* Expressions evaluate in array order and record key order. References start at `$in`, `$local.field` or `$state.field`. Use `["literal", value]` for uninterpreted data. Expressions include `add sub mul lt le eq and or not concat`. Boolean operators are strict. Only `choose` evaluates one selected branch. `call` runs an action with its own local scope against the same working state. `read` requests an observation.
* Steps execute in order. `let` creates a local, `put` replaces a state field, `if` scopes branch locals, `require` aborts on false and `emit` appends an intent. Return expressions see prior writes. Calls, steps and expression evaluations each consume one of 4096 units. Runtime call depth is limited to 48 frames. See the compiler and machine for draft byte limits.
* A missing read returns `suspended` with the identity of the request containing port, provider and input. The host supplies typed answers keyed by this digest and replays from the same starting snapshot. Identical reads share an answer within this transition. No partial state or intent is committed. A completed proposal records observation digests. A host needing future replay must retain the actual observations separately.
* A completed preview returns `proposed`, its record and the digest of that record. The local host replays inside a transaction, checks the approved digest and stores state, journal and pending effects together. A repeated commit of an accepted proposal returns its previous version. Delivery identifiers hash the pair `[approval,index]`. Delivery and trustworthy receipts are host responsibilities. No remote exactly once guarantee is implied.
* A compatible upgrade requires matching instance identity, equal state shapes and no pending effects. The host approves a plan covering both bindings, the current version and state digest. It advances the instance version without resetting state. Other changes need an explicit migration facility.

## Independent evaluation boundary

The [frozen vectors](v2-vectors.jsonl) contain one request and expected outcome per line. Successful proposals and suspensions compare in full. Rejections compare only the status. The [Node.js evaluator](../../tools/kernel-preview.mjs) consumes each request as a JSON line on stdin. It receives admitted programs and policies, derives transitive permissions and evaluates the transition without importing Python or the original host. It cannot admit arbitrary packages, persist state or authorize delivery.

This is an experimental local reference. Use trusted operators and isolated test data. Identity, signing, protected execution of untrusted artifacts, migrations, durable waiting workflows and production service adapters remain open. See [the sequencing and acceptance conditions](../../STRATEGY.md).
