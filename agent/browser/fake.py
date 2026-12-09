"""A scripted in-memory store implementing BrowserPort — for tests and until the Playwright session (#5) exists.

Pages: home/results (search box, results with "Add to cart"), cart, login (when sign-in is required),
checkout (payment summary with a Pay button that is always blocked here, like the real network block).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import parse_qs, urlparse

from agent.browser.port import BrowserActionError
from agent.schemas import Element, Observation


@dataclass(frozen=True)
class FakeProduct:
    name: str
    price_inr: int


@dataclass
class FakeBrowser:
    products: Mapping[str, FakeProduct] = field(default_factory=dict)
    base_url: str = "http://fake.store"
    delivery_fee_inr: int = 25
    free_delivery_from_inr: int = 199
    signin_required: bool = False
    otp_code: str = "424242"  # the code the fake "SMS" carries
    otps_sent: list[str] = field(default_factory=list)  # phones an OTP was sent to
    signed_in: bool = False
    otp_error: str = ""
    page: str = "home"
    payment_allowed: bool = False
    pays: int = 0
    pay_fail_once: bool = False
    orders: list[int] = field(default_factory=list)  # totals of placed orders
    pay_error: str = ""
    query: str = ""
    typed: str = ""
    cart: dict[str, int] = field(default_factory=dict)
    actions: list[str] = field(default_factory=list)
    _handlers: dict[int, Callable[[], None]] = field(default_factory=dict, repr=False)
    _inputs: set[int] = field(default_factory=set, repr=False)

    @classmethod
    def empty_store(cls, base_url: str = "http://fake.store") -> FakeBrowser:
        return cls(products={}, base_url=base_url)

    # --- BrowserPort -----------------------------------------------------------

    def observe(self) -> Observation:
        self._handlers, self._inputs = {}, set()
        elements: list[Element] = []

        def add(role: str, name: str, context: str = "", on_click: Callable[[], None] | None = None,
                is_input: bool = False) -> None:
            element_id = len(elements) + 1
            elements.append(Element(id=element_id, role=role, name=name, context=context))
            if on_click:
                self._handlers[element_id] = on_click
            if is_input:
                self._inputs.add(element_id)

        add("link", f"Cart ({sum(self.cart.values())})", on_click=lambda: self._go("cart"))
        if self.page in ("home", "results"):
            add("textbox", "Search groceries", is_input=True)
            add("button", "Search", on_click=self._search)
            text = ""
            if self.page == "results":
                hits = self._hits()
                text = "\n".join(f"{p.name} ₹{p.price_inr}" for _, p in hits) or "No products match."
                for pid, p in hits:
                    add("button", "Add to cart", f"{p.name} ₹{p.price_inr}", on_click=lambda pid=pid: self._add(pid))
            return Observation(url=self._url(), title="Store", text=text, elements=elements)
        if self.page == "cart":
            lines = self._lines()
            for pid, name, qty, line in lines:
                add("button", "Remove", f"{name} × {qty} = ₹{line}", on_click=lambda pid=pid: self._remove(pid))
            if lines:
                add("button", "Checkout", on_click=self._checkout)
            text = "\n".join(f"{n} × {q} = ₹{line}" for _, n, q, line in lines) or "Your cart is empty."
            return Observation(url=self._url(), title="Cart", text=text, elements=elements)
        if self.page == "login":
            add("textbox", "Mobile number", is_input=True)
            add("button", "Send OTP", on_click=self._send_otp)
            return Observation(url=self._url(), title="Sign in", text="Sign in to continue.", elements=elements)
        if self.page == "verify":
            add("textbox", "OTP", is_input=True)
            add("button", "Verify", on_click=self._verify)
            errors = [self.otp_error] if self.otp_error else []
            return Observation(url=self._url(), title="Enter OTP", text="We sent a 6-digit code.",
                               elements=elements, errors=errors)
        if self.page == "payment":
            return Observation(url=f"{self.base_url}/payment/o{len(self.orders)}", title="Payment",
                               text=f"Scan to pay ₹{self.orders[-1]}\nOrder o{len(self.orders)}: awaiting_payment",
                               elements=elements)
        if self.page == "pay_error":
            add("link", "Back", on_click=self._checkout)
            return Observation(url=f"{self.base_url}/pay", title="Store", text=self.pay_error, elements=elements,
                               errors=[self.pay_error])
        _, delivery, total = self._totals()
        text ="\n".join([*(f"{n} × {q}: ₹{line}" for _, n, q, line in self._lines()),
                          f"Delivery: ₹{delivery}", f"Total ₹{total}"])
        add("button", f"Pay ₹{total} with UPI", on_click=self._pay)
        return Observation(url=self._url(), title="Payment summary", text=text, elements=elements)

    def click(self, element_id: int) -> None:
        self.actions.append(f"click:{element_id}")
        if element_id not in self._handlers:
            raise BrowserActionError(f"No clickable element [{element_id}] on this page.")
        self._handlers[element_id]()

    def fill(self, element_id: int, text: str) -> None:
        self.actions.append(f"fill:{element_id}")
        if element_id not in self._inputs:
            raise BrowserActionError(f"Element [{element_id}] is not a text box.")
        self.typed = text

    def scroll(self, direction: Literal["up", "down"]) -> None:
        self.actions.append(f"scroll:{direction}")

    def goto(self, path: str) -> None:
        self.actions.append(f"goto:{path}")
        parsed = urlparse(path)
        if parsed.scheme or parsed.netloc or not path.startswith("/"):
            raise BrowserActionError("Only paths on this store are allowed.")
        routes = {"/": "home", "/cart": "cart", "/checkout": "checkout"}
        if parsed.path not in routes:
            raise BrowserActionError(f"Page {parsed.path} not found.")
        if parsed.path == "/" and "q" in parse_qs(parsed.query):
            self.query, self.page = parse_qs(parsed.query)["q"][0], "results"
            return
        self._checkout() if parsed.path == "/checkout" else self._go(routes[parsed.path])

    # --- store behaviour --------------------------------------------------------

    def _url(self) -> str:
        suffix = {"home": "/", "results": f"/?q={self.query}", "cart": "/cart", "login": "/login",
                  "verify": "/verify", "checkout": "/checkout", "pay_error": "/pay"}[self.page]
        return self.base_url + suffix

    def _go(self, page: str) -> None:
        self.page = page

    def _search(self) -> None:
        self.query, self.page = self.typed.strip(), "results"

    def _hits(self) -> list[tuple[str, FakeProduct]]:
        q = self.query.lower()
        return [(pid, p) for pid, p in self.products.items() if q and q in p.name.lower()]

    def _add(self, pid: str) -> None:
        self.cart[pid] = self.cart.get(pid, 0) + 1

    def _remove(self, pid: str) -> None:
        self.cart.pop(pid, None)

    def _lines(self) -> list[tuple[str, str, int, int]]:
        return [(pid, self.products[pid].name, qty, self.products[pid].price_inr * qty) for pid, qty in self.cart.items()]

    def _totals(self) -> tuple[int, int, int]:
        subtotal = sum(line for *_, line in self._lines())
        delivery = 0 if subtotal >= self.free_delivery_from_inr else self.delivery_fee_inr
        return subtotal, delivery, subtotal + delivery

    def _checkout(self) -> None:
        if not self.cart:
            self.page = "cart"
        else:
            self.page = "login" if self.signin_required and not self.signed_in else "checkout"

    def _send_otp(self) -> None:
        self.otps_sent.append(self.typed.strip())
        self.typed, self.otp_error, self.page = "", "", "verify"

    def _verify(self) -> None:
        if self.typed.strip() == self.otp_code:
            self.signed_in, self.otp_error = True, ""
            self._checkout()
        else:
            self.otp_error = "Wrong or expired OTP."

    def _pay(self) -> None:
        if not self.payment_allowed:
            raise BrowserActionError("Payment is not allowed in this step.")
        self.pays += 1
        if self.pay_fail_once and self.pays == 1:
            self.pay_error, self.page = "Payment gateway error. Please try again.", "pay_error"
            return
        self.orders.append(self._totals()[2])
        self.cart, self.page = {}, "payment"

    def allow_payment(self, allowed: bool) -> None:
        self.payment_allowed = allowed

    def pay_requests(self) -> int:
        return self.pays

    def capture_qr(self) -> bytes:
        if self.page != "payment":
            raise BrowserActionError("No payment QR on this page.")
        return b"\x89PNG fake qr"
