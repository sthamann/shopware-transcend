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

Compiler revision [9a2b1279](https://github.com/sthamann/shopware-transcend/commit/9a2b1279a16d4338cd4d45d5736e01844bd94b26), Linux x86_64, static mode. Each source tree was checked independently.

| Distribution | Files | Local | With imports | Native | Returned | Import | Raised | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Magento_SalesRule | 445 | 117 | 542 | 131 | 38 | 20 | 0 | 157 |
| Magento_Checkout | 837 | 111 | 723 | 432 | 12 | 75 | 0 | 211 |
| Magento_CatalogRule | 273 | 63 | 265 | 52 | 15 | 7 | 0 | 68 |
| SwagPayPal | 1449 | 1399 | 1354 | 1028 | 279 | 157 | 8 | 672 |
| woocommerce-gateway-stripe | 1268 | 458 | 2956 | 3654 | 120 | 456 | 0 | 177 |
| Total | 4272 | 2148 | 5840 | 5297 | 464 | 715 | 8 | 1285 |

All five source maps round trip byte for byte and all linked modules load. Of 2472 empty frames, 1285 rejected invocations have receiver dependencies. The empty frames deliberately omit that receiver. The compiler records one declaration diagnostic for the namespace in `phpstan-stubs/wp-cli.php` in the Stripe source distribution. It remains in the capsule. None of these measurements exercises a live payment.

Interface extraction found 30 settings, 233 screen or registration records, 181 template references and 219 resources. It translated 0 static class change handlers in this cohort. Screen records are metadata. They do not measure rendered or fully functional views.

## Application dispatch on the same calls

The [audit driver](../../tools/ucir_audit.py) also runs the application on the identical
2,472 public methods with zero declared parameters. Each invocation gets fresh state.
The stored application pin binds a result to the corresponding compiled program.
All 5,083 public exports, including methods with parameters, are counted separately.

| Distribution | Calls | Committed | Host import | Missing field | Raised | Rejected | Linked service sites | Event listeners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Magento_SalesRule | 215 | 68 | 116 | 24 | 0 | 7 | 17 | 3 |
| Magento_Checkout | 298 | 18 | 160 | 73 | 1 | 46 | 14 | 0 |
| Magento_CatalogRule | 90 | 23 | 49 | 18 | 0 | 0 | 12 | 0 |
| SwagPayPal | 1116 | 355 | 168 | 325 | 8 | 260 | 160 | 24 |
| woocommerce-gateway-stripe | 753 | 158 | 540 | 46 | 2 | 7 | 48 | 97 |
| Total | 2472 | 622 | 1033 | 486 | 11 | 320 | 251 | 124 |

The application finished 622 frames locally (25.2%), compared with 464 direct module
returns (18.8%). That is a net gain of 158. Among methods with receiver dependencies
the counts are 177 and 53. A missing field is a suspended `receiver.field` import.
The host import column excludes these fields. No suspended or rejected call is counted
as complete. A commitment returns proposed effects only. A compatible response to a
service request, a correct return value, an installed extension and a successful payment
all require separate evidence. A further 197 candidate event bindings are unresolved.
