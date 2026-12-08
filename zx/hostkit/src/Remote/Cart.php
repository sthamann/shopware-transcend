<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Checkout\Cart\Cart as ShopwareCart;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\SalesChannel\CartService;
use Shopware\Core\Framework\Validation\DataBag\RequestDataBag;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Host\Host;
use Zx\Host\Revive;

/**
 * The customer's cart. It lives in the shop; the host works on it through the Store API with the
 * context token the gateway handed over, so what the plugin's code does to the cart is what the
 * customer sees on the next page.
 */
class Cart extends CartService
{
    /** @var array<string, ShopwareCart> */
    private array $carts = [];

    public function __construct()
    {
    }

    /** The cart the shop sent along with the request; saves the first round trip. */
    public function seed(array $data): void
    {
        if (isset($data['token'])) {
            $this->carts[$data['token']] = self::revive($data);
        }
    }

    private static function revive(array $data): ShopwareCart
    {
        return Revive::object(ShopwareCart::class, $data);
    }

    private function load(SalesChannelContext $context): ShopwareCart
    {
        $cart = self::revive((array) Host::shop()->store('GET', '/checkout/cart', null, $context->getLanguageId()));

        return $this->carts[$cart->getToken()] = $cart;
    }

    public function setCart(ShopwareCart $cart): void
    {
        $this->carts[$cart->getToken()] = $cart;
    }

    public function hasCart(string $token): bool
    {
        return isset($this->carts[$token]);
    }

    public function createNew(string $token): ShopwareCart
    {
        Host::shop()->store('DELETE', '/checkout/cart');
        unset($this->carts[$token]);

        return new ShopwareCart($token);
    }

    public function getCart(string $token, SalesChannelContext $context, bool $caching = true, bool $taxed = false): ShopwareCart
    {
        if ($caching && isset($this->carts[$token])) {
            return $this->carts[$token];
        }

        return $this->load($context);
    }

    /** @return array<string, mixed> */
    private static function item(LineItem $item): array
    {
        $row = ['id' => $item->getId(), 'type' => $item->getType(), 'referencedId' => $item->getReferencedId(),
            'quantity' => $item->getQuantity(), 'stackable' => $item->isStackable(), 'removable' => $item->isRemovable()];
        if ($item->getLabel() !== null) {
            $row['label'] = $item->getLabel();
        }
        $payload = array_diff_key($item->getPayload(), ['id' => true]);
        if ($payload !== [] && $item->getType() !== LineItem::PRODUCT_LINE_ITEM_TYPE) {
            $row['payload'] = $payload;
        }

        return $row;
    }

    public function add(ShopwareCart $cart, LineItem|array $items, SalesChannelContext $context): ShopwareCart
    {
        $items = \is_array($items) ? $items : [$items];
        if ($items === []) {
            return $this->load($context);
        }
        $reply = Host::shop()->store('POST', '/checkout/cart/line-item', ['items' => array_map(self::item(...), array_values($items))], $context->getLanguageId());

        return $this->carts[$cart->getToken()] = self::revive((array) $reply);
    }

    public function changeQuantity(ShopwareCart $cart, string $identifier, int $quantity, SalesChannelContext $context): ShopwareCart
    {
        return $this->update($cart, [['id' => $identifier, 'quantity' => $quantity]], $context);
    }

    public function update(ShopwareCart $cart, array $items, SalesChannelContext $context): ShopwareCart
    {
        $reply = Host::shop()->store('PATCH', '/checkout/cart/line-item', ['items' => array_values($items)], $context->getLanguageId());

        return $this->carts[$cart->getToken()] = self::revive((array) $reply);
    }

    public function remove(ShopwareCart $cart, string $identifier, SalesChannelContext $context): ShopwareCart
    {
        return $this->removeItems($cart, [$identifier], $context);
    }

    public function removeItems(ShopwareCart $cart, array $ids, SalesChannelContext $context): ShopwareCart
    {
        $reply = Host::shop()->store('POST', '/checkout/cart/line-item/delete', ['ids' => array_values($ids)], $context->getLanguageId());

        return $this->carts[$cart->getToken()] = self::revive((array) $reply);
    }

    public function order(ShopwareCart $cart, SalesChannelContext $context, RequestDataBag $data): string
    {
        $reply = Host::shop()->store('POST', '/checkout/order', $data->all(), $context->getLanguageId());
        unset($this->carts[$cart->getToken()]);

        return (string) ($reply['id'] ?? '');
    }

    public function recalculate(ShopwareCart $cart, SalesChannelContext $context): ShopwareCart
    {
        return $this->load($context);
    }

    public function deleteCart(SalesChannelContext $context): void
    {
        Host::shop()->store('DELETE', '/checkout/cart');
        unset($this->carts[$context->getToken()]);
    }

    public function reset(): void
    {
        $this->carts = [];
    }
}
