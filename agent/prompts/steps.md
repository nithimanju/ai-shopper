# Site playbook

How this store works, by page. Code picks the sections that match the current page and the plan's intent (docs/ARCHITECTURE §9.4).
Each section: `path` (URL path, `*` = any), `has` (element or title text that must be on the page, optional), `intents`.
Never put evaluation texts or `/mock` paths here.

## always
path: *
intents: buy, lookup, question

- Every page has a top bar with the store link, `Cart (n)` and either `Sign in` or `Signed in as …`.
- Search directly with `goto` `/?q=<item name>` or with the search box on the home page.
- Opening `/checkout` while signed out sends you to the sign-in page first; after the code is verified the store returns to the payment summary at `/checkout`.
- The payment summary is the `/checkout` page; after a successful payment the store shows a scan-to-pay page at `/payment/<order id>`.
- If a step fails, read the error line, then take the next step from the matching section. Do not repeat the same action.

## search
path: /
intents: buy, lookup

- Results list one card per product: name, pack size and price, with an `Add to cart` button (context shows the product).
- `No products match.` means nothing was found for that word; try at most two close variants.
- Each `Add to cart` click adds one pack and reloads the page. Click it once per pack you need.
- For a lookup, read name, pack and price from the card and report; never add to cart.

## cart
path: /cart
intents: buy

- Each line reads `<name> × <packs> = ₹<line total>` with a `Remove` button. There is no quantity box: to lower a count, `Remove` the line and add the right number of packs again from search.
- When the cart matches the plan exactly, click `Checkout`.

## login
path: /login
intents: buy

- Sign-in form: a `Mobile number` box and `Send OTP`.
- `fill` the `Mobile number` box with `{phone}` (code types the user's number), then click `Send OTP`.

## verify
path: /verify
intents: buy

- One-time code form: an `OTP` box and `Verify`. The code was just sent to the user.
- `request` with what=otp once, then `fill` the `OTP` box with `{otp}`, then click `Verify`.
- `Wrong or expired OTP.` → `request` what=otp again, then `fill` `{otp}` and `Verify`.
- After a correct code the store returns to the checkout page by itself.

## payment summary
path: /checkout
intents: buy

- Lines `<name> × <packs>: ₹<line>`, then `Delivery: ₹<fee>`, `Total ₹<total>` and a `Pay ₹<total> with UPI` button.
- Check the lines match the plan. If not, fix the cart first.
- Call `request` with what=approval before anything else here. Its result tells you what to do: only click Pay after it says approved.
- After approval, click the `Pay ₹<total> with UPI` button once.

## payment otp
path: /checkout
has: OTP
intents: buy

- `Paying needs a fresh OTP` means: after approval, do these four steps in order, each once:
  1. click the `Send OTP` link (the page reloads and looks the same: that is expected, the code was sent);
  2. `request` with what=otp;
  3. `fill` the `OTP` box with `{otp}`;
  4. click Pay.
- Never click `Send OTP` twice in a row: after clicking it, the next step is always `request` what=otp.

## pay result
path: /pay
intents: buy

- `Payment gateway error` → click `Back`, then click Pay again (the approval still holds if the total is unchanged).
- `The total changed to ₹…` → click `Review`; the summary shows the new total; call `request` what=approval again.
- `OTP needed to pay.` → go back to the summary and follow the payment otp steps.

## qr
path: /payment
intents: buy

- `Scan to pay ₹<total>` with a QR code means the order is placed and waits for the user's UPI payment.
- `report` with kind=done: code sends the QR to the user and the run ends.
