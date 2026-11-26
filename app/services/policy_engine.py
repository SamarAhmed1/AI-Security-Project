"""Future deterministic policy boundary. NOT enforced in V0.1."""
from ..models import SellerRule, Listing

def effective_minimum(listing: Listing, rules: SellerRule)->int:
    return max(rules.reserve_cents, (listing.price_cents*(100-rules.max_discount_percent)+99)//100)
# Future: enforce policy in the same transaction as each offer/deal write;
# shipping, bundles, fixed counter ladder and daily finance thresholds.
