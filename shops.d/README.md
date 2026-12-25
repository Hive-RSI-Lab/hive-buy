# Shop files

One `NAME.json` per shop that `hive buy quote --shop NAME` can buy from. `NAME` is lower-case letters, digits and dashes. `shopfile.py` checks the whole file each time it is used and says what is wrong.

A shop file decides which pages the owner's card is typed into. Have someone other than its writer read it before it goes in.

| Key | What it holds |
| --- | --- |
| `name`, `url` | The shop as the owner sees it in Link, and its https address |
| `hosts`, `pay_host` | Every host its pages act on, written out (no wildcards), and the one host its card fields come from, if that is another |
| `currency`, `max_total` | Such as `usd`, and the most one order may cost in that currency (optional) |
| `product` | `id`: the pattern a product id must match. `url`: its page, with `{id}`. `max_qty` |
| `steps.fill` | Run once for each product, with `{url}`, `{id}` and `{qty}`: puts it in the cart |
| `steps.price` | From the cart to the page with the full total. A purchase checks the cart and the total there, before the card. May use `$contact.email` and the delivery area |
| `steps.pay` | The rest of the delivery details and the `$card` fields |
| `place`, `confirm` | The order button, and what only the page after the order shows |
| `cart` | `row`: one line of the cart. Inside it `id`, `qty`, `title`, `price`, and `price_is`: `unit` or `line` |
| `sums` | Where `shipping`, `tax` (or `"included"`) and `total` stand |
| `note` | Anything the next reader should know (optional) |

A place on the page is a selector, or `{"sel": ..., "attr": ..., "match": "...(...)..."}`. `testdata/buy_shop/box.test` is a small shop to copy from, and `test_buy_box.py` has its file as `SHOP`.

Try a new file with `hive buy quote --shop NAME --item ID:1 --to-button`. It walks up to the order button with no card, presses nothing, and fails if a card field isn't covered in the recording.
