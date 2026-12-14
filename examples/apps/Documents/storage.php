<?php
function storageCost($pages) {
    return price_per_page($pages) + 1;
}
