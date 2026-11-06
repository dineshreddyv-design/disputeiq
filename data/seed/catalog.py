"""Fixed seed catalogue: synthetic members, instruments and merchants. No real people or accounts.

Merchant names are well-known Indian brands used only as labels in a mocked demo; amounts,
MCCs and acquirers are illustrative.
"""

from dataclasses import dataclass
from datetime import date

from services.api.enums import InstrumentType as IT  # noqa: N817  (keeps the table compact)

ANCHOR = date(2026, 11, 6)  # the demo "today" the mockup is drawn against (matches DEMO_TODAY)
WINDOW_DAYS = 90
RANDOM_SEED = 20261106


@dataclass(frozen=True)
class MemberSpec:
    id: int
    display_name: str
    account_opened_on: date


@dataclass(frozen=True)
class InstrumentSpec:
    id: int
    member_id: int
    type: IT
    masked_id: str
    network: str
    label: str


@dataclass(frozen=True)
class MerchantSpec:
    name: str
    mcc: str
    acquirer: str
    min_rupees: int
    max_rupees: int
    weight: int  # how often it appears
    rails: tuple[IT, ...]  # instrument types this merchant is typically paid with


MEMBERS = (
    MemberSpec(1, "Rahul M.", date(2019, 6, 14)),
    MemberSpec(2, "Priya S.", date(2022, 1, 10)),
    MemberSpec(3, "Arjun K.", date(2026, 9, 20)),  # new account: < 90 days old on the demo date
)

INSTRUMENTS = (
    InstrumentSpec(1, 1, IT.CREDIT_CARD, "••8812", "VISA", "Credit card"),
    InstrumentSpec(2, 1, IT.DEBIT_CARD, "••4417", "RUPAY", "Debit card"),
    InstrumentSpec(3, 1, IT.UPI, "rahul.m@okhdfc", "NPCI", "UPI"),
    InstrumentSpec(4, 2, IT.CREDIT_CARD, "••3056", "MASTERCARD", "Credit card"),
    InstrumentSpec(5, 2, IT.UPI, "priya.s@oksbi", "NPCI", "UPI"),
    InstrumentSpec(6, 3, IT.DEBIT_CARD, "••7391", "RUPAY", "Debit card"),
    InstrumentSpec(7, 3, IT.UPI, "arjun.k@ybl", "NPCI", "UPI"),
)

_ALL = (IT.CREDIT_CARD, IT.DEBIT_CARD, IT.UPI)
_CARDS = (IT.CREDIT_CARD, IT.DEBIT_CARD)

MERCHANTS = (
    MerchantSpec("Swiggy", "5814", "Axis Bank", 120, 900, 14, _ALL),
    MerchantSpec("Zomato", "5814", "HDFC Bank", 150, 1100, 12, _ALL),
    MerchantSpec("BigBasket", "5411", "ICICI Bank", 400, 4500, 7, _ALL),
    MerchantSpec("Blinkit", "5411", "HDFC Bank", 90, 1500, 9, _ALL),
    MerchantSpec("Zepto", "5411", "Axis Bank", 80, 1200, 8, (IT.UPI, IT.CREDIT_CARD)),
    MerchantSpec("DMart", "5411", "Kotak Mahindra Bank", 300, 5000, 4, _ALL),
    MerchantSpec("Amazon.in", "5399", "Axis Bank", 199, 25000, 8, _ALL),
    MerchantSpec("Flipkart", "5399", "ICICI Bank", 249, 30000, 6, _ALL),
    MerchantSpec("Myntra", "5651", "ICICI Bank", 499, 6000, 4, _CARDS + (IT.UPI,)),
    MerchantSpec("Nykaa", "5977", "HDFC Bank", 299, 4000, 3, _ALL),
    MerchantSpec("Uber", "4121", "HDFC Bank", 90, 900, 10, (IT.UPI, IT.CREDIT_CARD)),
    MerchantSpec("Ola", "4121", "Yes Bank", 80, 800, 6, (IT.UPI, IT.DEBIT_CARD)),
    MerchantSpec("Airtel", "4814", "Axis Bank", 199, 999, 4, (IT.UPI, IT.CREDIT_CARD)),
    MerchantSpec("Jio", "4814", "ICICI Bank", 149, 799, 4, (IT.UPI, IT.DEBIT_CARD)),
    MerchantSpec("IRCTC", "4112", "State Bank of India", 300, 4500, 3, _ALL),
    MerchantSpec("MakeMyTrip", "4722", "ICICI Bank", 2500, 45000, 2, _CARDS),
    MerchantSpec("BookMyShow", "7832", "HDFC Bank", 200, 1800, 3, _ALL),
    MerchantSpec("Netflix", "4899", "HDFC Bank", 149, 649, 2, (IT.CREDIT_CARD,)),
    MerchantSpec("Apollo Pharmacy", "5912", "Axis Bank", 120, 2500, 3, _ALL),
    MerchantSpec("Indian Oil", "5541", "State Bank of India", 500, 4000, 4, _ALL),
    MerchantSpec("Croma", "5732", "HDFC Bank", 999, 60000, 1, _CARDS),
    MerchantSpec("Starbucks", "5814", "Kotak Mahindra Bank", 250, 900, 3, _ALL),
)

# How many generated (random) transactions each member gets, on top of the fixed ones.
RANDOM_TXN_COUNTS = {1: 214, 2: 160, 3: 120}
