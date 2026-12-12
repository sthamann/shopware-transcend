# Cross platform package checks

The audit runs the standard compiler offline on five unmodified source distributions.
It checks each restored file against the original input map, loads the linked
module in Rust and tries every public translated body with no declared parameters.
The direct module test sends empty arguments with no receiver. The application test
runs the same calls with compiled defaults, statically linked services and snapshot ports.
Neither test supplies external services, manual routes or model answers.
It never imports the guest into PHP, Node or a shop. Test and dependency code
are outside the method scan. Files from these areas remain in the source capsule.

## Reproduce

Install the tools described in [CONVERT.md](../../CONVERT.md). From the repository
root, start with a fresh temporary directory. These commands fetch public Git objects.
They do not run installer scripts from the extensions.

```sh
set -eu
sources=$(mktemp -d)
fetch_package() {
    directory="$sources/$1"
    upstream="$2"
    revision="$3"
    shift 3
    git init -q "$directory"
    git -C "$directory" remote add origin "https://github.com/$upstream.git"
    git -C "$directory" fetch --quiet --depth=1 --filter=blob:none origin "$revision"
    test "$(git -C "$directory" rev-parse FETCH_HEAD)" = "$revision"
    git -C "$directory" checkout FETCH_HEAD -- "$@"
}
fetch_package SwagPayPal shopware/SwagPayPal c7ff5175e8e417df9edb8fff8ffca549608cc7fa .
fetch_package woocommerce-gateway-stripe woocommerce/woocommerce-gateway-stripe 2712cb66c23c1edeb5d9ae977f719dad2c92b829 .
fetch_package Magento magento/magento2 cac887c1493627cec29d77699fcfbebf49022d02 app/code/Magento/Checkout app/code/Magento/SalesRule app/code/Magento/CatalogRule
python3 tools/ucir_audit.py \
    "$sources/Magento/app/code/Magento/SalesRule" \
    "$sources/Magento/app/code/Magento/Checkout" \
    "$sources/Magento/app/code/Magento/CatalogRule" \
    "$sources/SwagPayPal" "$sources/woocommerce-gateway-stripe" > "$sources/results.jsonl"
cat "$sources/results.jsonl"
```

The same command accepts individual source directories from other vendors.
Use a private working directory and trusted toolchains. Avoid installing guest
dependencies just to run these checks.

## Interpretation

* **Local** means no external import is declared in the translated call graph.
  An instance can still require a configured receiver and compatible values.
* **With imports** means the translated body can ask a host for an operation.
  Branches may exit before making that request.
* **Native** means that the procedure still requires the source environment.
  Static counts include private routines and anonymous callbacks.
* **Returned**, **raised**, **import** and **rejected** are actual outcomes for
  the narrower empty input test. Each frame appears exactly once. A missing
  receiver or unsupported input can cause a rejection. The receiver subset is
  included in the counts.
* A returned value is not a comparison with a running shop. The test makes no
  network requests and cannot establish checkout or payment equivalence.

The source hashes in [the recorded run](package-audit.jsonl) cover the normalized
input files. The audit fails on conversion failure, changed source bytes, module
load failure, skipped parsers or unresolved runtime syntax errors. Declaration
diagnostics and unresolved application behavior require separate review.

## Recorded result

The [compiler](https://github.com/sthamann/shopware-transcend/commit/d59aa63a0f968530a17dd3eb94bec551264c8f36)
ran in static mode on Linux x86_64. Each distribution was converted independently.
All 4,272 files were restored byte for byte. Of 13,285 procedures, 8,618 have a
translated body, up from 7,988. The rest still need their native environment.
There is one declaration diagnostic in the Stripe PHPStan stub for WP CLI.

| Distribution | Files | Local | With imports | Native | Returned | Import | Raised | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Magento_SalesRule | 445 | 117 | 556 | 117 | 38 | 20 | 0 | 159 |
| Magento_Checkout | 837 | 113 | 742 | 411 | 12 | 76 | 0 | 212 |
| Magento_CatalogRule | 273 | 63 | 270 | 47 | 15 | 7 | 0 | 70 |
| SwagPayPal | 1449 | 1400 | 1503 | 878 | 279 | 169 | 8 | 682 |
| woocommerce-gateway-stripe | 1268 | 489 | 3365 | 3214 | 122 | 531 | 0 | 181 |
| Total | 4272 | 2182 | 6436 | 4667 | 466 | 803 | 8 | 1304 |

## Same calls across compiler revisions

The [baseline](https://github.com/sthamann/shopware-transcend/blob/fcccbd50348b9dea77752ec6bba4e7650719ed50/tests/ucir/package-audit.jsonl)
had 2,472 eligible methods. To reproduce the comparison, use this revision's
[audit driver](../../tools/ucir_audit.py) in both working trees. Put a copy in
the baseline checkout's tools directory so it imports the baseline compiler.
Use the same input paths and Rust binary. Add `--save-frames "$sources/frames"`
to the baseline invocation, then `--compare-frames "$sources/frames"` to the new one.
The source digest identifies each package. File path, source range and symbol
identify each method. Missing or ambiguous matches fail the audit.

| Application result | Baseline | New, same methods | New, all methods |
| --- | ---: | ---: | ---: |
| Committed | 622 | 634 | 636 |
| Host import | 1033 | 1182 | 1278 |
| Missing field | 486 | 633 | 641 |
| Raised | 11 | 11 | 11 |
| Rejected | 320 | 12 | 15 |
| Total | 2472 | 2472 | 2581 |

On the same methods the local completion rate went from 25.2% to 25.6%.
The main change was a net increase of 296 suspensions and 12 completions
alongside 308 fewer rejections. An explicit dependency makes the next input
visible. It does not complete the call. A missing field is a suspended
`receiver.field` request, excluded from the host import column. A commitment
includes proposed effects only. A compatible response, an installed extension
and payment equivalence all require separate evidence.

## Application dispatch on all current methods

| Distribution | Calls | Committed | Host import | Missing field | Raised | Rejected | Linked service sites | Event listeners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Magento_SalesRule | 217 | 68 | 125 | 24 | 0 | 0 | 18 | 3 |
| Magento_Checkout | 300 | 20 | 184 | 92 | 1 | 3 | 31 | 0 |
| Magento_CatalogRule | 92 | 23 | 51 | 18 | 0 | 0 | 12 | 0 |
| SwagPayPal | 1138 | 358 | 309 | 460 | 8 | 3 | 342 | 41 |
| woocommerce-gateway-stripe | 834 | 167 | 609 | 47 | 2 | 9 | 54 | 123 |
| Total | 2581 | 636 | 1278 | 641 | 11 | 15 | 457 | 167 |

Every call starts with fresh state. The additional 109 methods are included here.
The catalogues expose 5,446 entries including parameterized methods and views.
Linked service sites rose from 251 to 457 and listeners from 124 to 167.
There are 154 unresolved event bindings, down from 197.

## View execution

| Distribution | Settings | Screen records | Resources | Templates | Matched fragment | Requires host |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Magento_SalesRule | 8 | 9 | 1 | 5 | 2 | 3 |
| Magento_Checkout | 21 | 56 | 2 | 80 | 33 | 47 |
| Magento_CatalogRule | 0 | 2 | 1 | 2 | 0 | 2 |
| SwagPayPal | 0 | 140 | 93 | 94 | 4 | 90 |
| woocommerce-gateway-stripe | 1 | 26 | 122 | 0 | 0 | 0 |
| Total | 30 | 233 | 219 | 181 | 39 | 142 |

For each compiled fragment the audit passes the generated sample to the
standalone Rust module and then dispatches the same request through the
application. A match requires a returned list, committed transaction and
identical node data. Both paths use the same Rust engine. This checks linkage
and execution, without comparing pixels, interactions or business behavior
against the source shop. Samples can contain placeholders. Review the
[observable inputs and omissions](../../APPLICATION.md#ui-and-host-context)
before supplying real data. Settings, resource references and screen records
are inventory counts. The source capsule preserves unsupported files.
