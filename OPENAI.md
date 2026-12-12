# Optional OpenAI compiler for UCIR

The compiler asks a model about a registered entry point, lets it request related methods and
checks its decisions in the actual Rust runtime before linking. The model runs during packaging only.
The Shopware adapter and the deployed plan need no API key. Imported packages remain partial.

## Try a guarded fee

Follow the [UCIR setup](UCIR.md) first. Use a fresh output directory. Review the preview before
sending anything. The example charges €2.50 net below €45 net and stops at exactly €45.

```sh
python3 -m zx ucir ai-preview examples/ucir/guarded-fee
python3 -m zx ucir pack examples/ucir/guarded-fee --openai --ask-key \
  --ai-target M0 --ai-rounds 3 --ai-calls 3 -o zx-out/guard.ucir
python3 -m zx ucir inspect zx-out/guard.ucir
python3 -m zx ucir link zx-out/guard.ucir --tenant demo -o zx-out/guard-review
```

Open `zx-out/guard-review/studio.html` to see the source location, model, number of requests,
test results and the attempt history. Linking requires a portable decision. If the agent abstains
or fails verification, inspect the package diagnostics. No command above deploys anything.

Supply a project key interactively with `--ask-key` or via `OPENAI_API_KEY` from a secret manager.
Never put the key in an input directory, a command argument or a settings file. The optional
`ZX_UCIR_KEY` authenticates packages separately. A capsule **retains the original source files**.
Keep it private. Avoid uploading any source you are not authorized to share.

## What gets sent

Without `--openai`, compilation and preview stay local. With it, the compiler sends a bounded
catalogue of identifiers, the selected method and requested helper bodies as normalized PHP,
platform, hook, profile, declared date keys, selected configuration values, public constants and
feedback. Comments are removed. Most strings become per-method aliases such as `S0`.
For eligible WooCommerce callbacks the compiler also supplies a structured control
flow with monetary amounts normalized to integer cents. Variables are anonymous
and display strings are represented by handles. This information is included in
the offline preview. Some unsupported or sensitive methods are excluded. Identifiers, numbers and program structure
can still be confidential. Inspect the preview of **all** available helpers. Target selection limits
entry points, and the model may still request helpers from the catalogue. External reference carts
and expected values stay local. A model can receive a mismatch signal or a synthetic counterexample.

The client uses the [Responses API](https://developers.openai.com/api/docs/api-reference/responses/create)
with a strict JSON schema and `store: false`. There is no redirect, shell, file access or code execution
tool for the model. Check your organization's API data controls. The storage flag alone provides
no guarantee of zero retention. Use `--ai-model` or `ZX_OPENAI_MODEL` to override `gpt-5.4-mini`.
The defaults are eight HTTP attempts per package, including retries, and three steps per target.
The ranges are 1 to 100 and 1 to 6 respectively. Each call permits up to 2,400 output tokens.
Calls incur API charges. The report counts usage returned by completed requests. The call budget
does not impose a monetary cap. Transport failures abort packaging without writing a capsule.

## Decision procedure

1. Static analysis finds supported WooCommerce fee and checkout hooks, Magento 2 observers and totals,
   and Shopware plugin cart processors and validators. Previously unmatched entries get priority.
   Repeat `--ai-target` to narrow the selection. Use the same `--settings` for preview and pack.
2. The model may request up to four additional method IDs per step and eight methods total, propose
   up to four decisions or abstain. Local validation limits output to fees, percentage discounts,
   rejections and declared checkout dates. No model generated PHP, JavaScript, SQL or Wasm is accepted.
3. For directly registered global WooCommerce fee callbacks with a small supported grammar, an
   independent interpreter reads the source AST. It handles literal amounts, net and tax, assignments,
   arithmetic, conditions and early returns. The Rust plan is evaluated around source and proposal
   boundaries. Other entries can use independent reference cases. Tests model EUR in integer cents.
4. A mismatch can trigger a repair. A failed holdout ends the attempt without returning that example.
   Removing a rule or condition must change at least one result. Unexercised additions stay advisory.
   A finite test suite can miss bugs. Check tax, rounding, configuration, interaction between extensions
   and other effects in a staging shop before deployment.

| Report status | Impact on the plan |
| --- | --- |
| `verified_cases` | Tests against source or trusted references passed. The candidate enters the review plan. |
| `agreement` | The candidate matches existing lowering on a synthetic grid. Existing rules remain unchanged. |
| `proposal`, `insufficient_coverage` | Advisory only. Inspect the candidate in the manifest. |
| `mismatch`, `holdout_failed`, `invalid`, `abstained`, `context_only` | No change from that attempt. Review existing behavior independently. |

Static lowering is retained when a candidate fails, even when a supplied trace disagrees. Review
diagnostics before using a partial plan. Edited rules require fresh tests. Persist a reviewed,
signed capsule when reproducibility matters. Repeating an API call may change the result.

## Trusted references for all three platforms

Pass `--ai-reference cases.json` from outside the extension directory. Only use independent data
from a trusted harness. Bind the file to the fingerprint from `ai-preview`, which covers original
files, platform, owner and effective settings. The fingerprint detects stale fixtures. It does not
authenticate the creator of the traces. Each method needs 4 to 256 distinct inputs with at least
two different expected outcomes in each group. This excerpt shows one case.

```json
{
  "fingerprint": "<replace with preview fingerprint>",
  "cases": {
    "M0": [
      {
        "request": {"items": [{"id":"p","gross":5354,"net":4499,"qty":1,"topseller":false}]},
        "expected": {
          "effects": [{"op":"fee","net":250,"tax":"goods","label":"Handling"}],
          "errors": [],
          "order_fields": {}
        },
        "holdout": false
      }
    ]
  }
}
```

An expected result projects the single method's Rust response, using proposals without owner or
rule ID as `effects`. Row amounts are line totals. An optional `checkout` contains `today` and
`fields`. Labels are part of the comparison. A unique existing or public trace label can be
referenced using the token `original`. No original display text is needed in the prompt.

## Measure the contribution

```sh
python3 -m unittest discover -s tests -p 'test_ucir*.py'
python3 tools/ucir_parity.py
python3 tools/ucir_openai_eval.py
python3 tools/ucir_openai_eval.py --live --ask-key
```

The first command uses scripted HTTP responses. The parity check runs trusted repository PHP
fixtures against Rust. The evaluation rewrites one numeric comparison per platform to reverse
its operands while preserving semantics. It checks the original rules against the PHP fixtures,
then scores the static compiler on the rewritten source. Per platform 91 carts are available for
verification, with a separate 45 reserved for final evaluation. An absent rule can still match
a cart where nothing should happen. Check the rule count too. The evaluation measures the selected
pricing effect using normalized labels, not the whole plugin. Only the last command calls OpenAI
(up to 18 requests). It exits unsuccessfully if any target fails admission or a final case differs.

## Specialize an import

A missing pure function can be learned from reviewed observations of an existing
extension. The job starts from an application pin, replays all original transactions,
asks for a bounded expression and then tries the whole application again without the
selected host responses. This is an experimental translation path. Never mark a write,
authorization decision, external service with changing state, payment, stock update,
clock or random number generator as pure.

Set `OPENAI_API_KEY` in the local environment and run the following command using
a new output directory. Review the [application contract](APPLICATION.md) first.

```sh
python3 -m zx specialize "$out" recordings.json --sha256 "$pin" -o zx-out/candidate
```

The input is a JSON object with the following fields.

| Field | Meaning |
| --- | --- |
| `pin` | SHA256 of the original application |
| `owner` | Package ID on the suspended call |
| `symbol` | Exact imported function, method or static symbol |
| `pure` | Explicit assertion that the result depends only on the supplied arguments |
| `samples` | 4 to 32 records each containing a boolean `holdout` and a complete `transaction` with its original ordered `answers` |

Every sample must reach a commitment and contain exactly one selected reply.
Use distinct arguments, with at least two different outcomes in each partition.
The model sees only the public examples with string values and keys replaced
by opaque identifiers. Numeric values and structure remain visible. Review data
before sending it. The limit is three model calls, including any public repairs.
The first candidate passing training gets one blind evaluation. A mismatch stops
the job. Blind labels and outputs are never sent back to the model.

Rust installs the inferred expression as a private build candidate for every
unresolved call to that symbol from the owner. It then repeats all transactions,
including blind ones. It requires the new provider to run and compares values,
state and proposed effects to the original results. No matching candidate means
no download. On success, inspect `evidence.json`, `application.json` and the
freshly pinned `ZxApplication.zip`. Use the new application pin for local dispatch.
The original release remains unchanged. This check covers the supplied examples
only. Simulated responses establish consistency with those simulations. Compare
against additional real traces and review all call sites before deployment.
