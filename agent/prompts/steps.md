# Site playbook

How this store works, by page. Code picks the sections that match the current page and the plan's intent (docs/ARCHITECTURE §9.4).
Each section: `path` (URL path, `*` = any), `has` (element or title text that must be on the page, optional), `intents`, and `leaves` (names of elements that take you to another page; code stops a queue of actions right after one of them).
Each page section ends with **Actions on this page**: the only actions that belong to that page, in order. Never queue an action for the next page.
Never put evaluation texts or `/mock` paths here.

## always
path: *
intents: buy, lookup, question
leaves: Cart, FreshCart, Sign in

- Every page has a top bar with the store link, `Cart (n)` and either `Sign in` or `Signed in as …`.
- Search directly with `goto` `/?q=<item name>` or with the search box on the home page.
- Opening `/checkout` while signed out sends you to the sign-in page first; after the code is verified the store returns to the payment summary at `/checkout`.
- The payment summary is the `/checkout` page; after a successful payment the store shows a scan-to-pay page at `/payment/<order id>`.
- If a step fails, read the error line, then take the next step from the matching section. Do not repeat the same action.

## search
path: /
intents: buy, lookup
leaves: Search

- Results list one card per product: name, pack size and price, with an `Add to cart` button (context shows the product).
- `No products match.` means nothing was found for that word; try at most two close variants.
- Each `Add to cart` click adds one pack and reloads the same page.
- For a lookup, read name, pack and price from the card and report; never add to cart.

Actions on this page:
- `fill` the `Search groceries` box with the item → click `Search` (leaves: last in a queue).
- click `Add to cart` on the right card, once per pack needed (stays: may be queued several times).
- then `goto` `/cart` (leaves: last in a queue).
- Not on this page: sign-in, codes, approval, Pay.

## cart
path: /cart
intents: buy
leaves: Checkout, Remove

- Each line reads `<name> × <packs> = ₹<line total>` with a `Remove` button. There is no quantity box: to lower a count, `Remove` the line and add the right number of packs again from search.
- When the cart matches the plan exactly, click `Checkout`.

Actions on this page:
- click `Remove` on a line that should not be there (reloads: last in a queue).
- click `Checkout` (leaves: last in a queue).

## login
path: /login
intents: buy
leaves: Send OTP

- Sign-in form: a `Mobile number` box and `Send OTP`.

Actions on this page:
- `fill` the `Mobile number` box with `{phone}` (code types the user's number) → click `Send OTP` (leaves: last in a queue).

## verify
path: /verify
intents: buy
leaves: Verify

- One-time code form: an `OTP` box and `Verify`. The code was just sent to the user.
- `Wrong or expired OTP.` → `request` what=otp again, then `fill` `{otp}` and `Verify`.
- After a correct code the store returns to the checkout page by itself.

Actions on this page:
- if `<memory>` has no new code yet: `request` with what=otp (pauses the run: alone or last in a queue).
- after the user gave the code: `fill` the `OTP` box with `{otp}` → click `Verify` (leaves: last in a queue).

## payment summary
path: /checkout
intents: buy
leaves: Pay

- Lines `<name> × <packs>: ₹<line>`, then `Delivery: ₹<fee>`, `Total ₹<total>` and a `Pay ₹<total> with UPI` button.
- Check the lines match the plan. If not, fix the cart first.
- Call `request` with what=approval before anything else here. Its result tells you what to do: only click Pay after it says approved.

Actions on this page:
- before approval: `request` with what=approval (pauses the run: alone or last in a queue).
- after approval: click the `Pay ₹<total> with UPI` button (leaves: last in a queue).

## payment otp
path: /checkout
has: OTP
intents: buy
leaves: Send OTP

- `Paying needs a fresh OTP` means: after approval, do these four steps in order, each once:
  1. click the `Send OTP` link (the page reloads and looks the same: that is expected, the code was sent);
  2. `request` with what=otp;
  3. `fill` the `OTP` box with `{otp}`;
  4. click Pay.
- Never click `Send OTP` twice in a row: after clicking it, the next step is always `request` what=otp.

Actions on this page:
- click `Send OTP` (reloads: last in a queue), then `request` what=otp (pauses: alone).
- after the user gave the code: `fill` the `OTP` box with `{otp}` → click Pay (leaves: last in a queue).

## pay result
path: /pay
intents: buy
leaves: Back, Review

- `Payment gateway error` → click `Back`, then click Pay again (the approval still holds if the total is unchanged).
- `The total changed to ₹…` → click `Review`; the summary shows the new total; call `request` what=approval again.
- `OTP needed to pay.` → go back to the summary and follow the payment otp steps.

Actions on this page:
- click `Back` or `Review` (leaves: alone).

## qr
path: /payment
intents: buy

- `Scan to pay ₹<total>` with a QR code means the order is placed and waits for the user's UPI payment.

Actions on this page:
- `report` with kind=done: code sends the QR to the user and the run ends (alone).
