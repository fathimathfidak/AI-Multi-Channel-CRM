import os
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

import requests


OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3.2:1b"
DEFAULT_OLLAMA_TIMEOUT_SECONDS = 300

_DISCOUNT_QUESTION = re.compile(
    r"\b(?:discounts?|offers?|offering|percentage\s+off|percent\s+off)\b"
    r"|\boff\s+(?:on|for)\b",
    re.IGNORECASE,
)
_PRICE_QUESTION = re.compile(
    r"\b(?:price|pricing|cost|how much)\b",
    re.IGNORECASE,
)
_TAX_QUESTION = re.compile(r"\btax(?:es)?\b", re.IGNORECASE)
_DESCRIPTION_QUESTION = re.compile(
    r"\b(?:description|details|specifications?|specs|features?|"
    r"tell me about|information)\b",
    re.IGNORECASE,
)
_NAME_QUESTION = re.compile(
    r"\b(?:name|model)\b|\bwhich\s+(?:car|vehicle|product)\s+is\s+this\b",
    re.IGNORECASE,
)
_QUESTION_MARKER = re.compile(
    r"\?|\b(?:what|which|who|where|when|why|how|does|do|is|are|can|"
    r"could|will|would|has|have|warranty|mileage|range|engine|battery|"
    r"fuel|color|colour|year|transmission|availability|available|stock)\b",
    re.IGNORECASE,
)
_CONVERSATIONAL_MESSAGE = re.compile(
    r"\b(?:hi|hello|hey|thanks|thank you|interested|love|nice|beautiful|"
    r"great)\b",
    re.IGNORECASE,
)


def _ollama_timeout_seconds() -> int:
    raw_timeout = os.getenv(
        "OLLAMA_TIMEOUT_SECONDS",
        str(DEFAULT_OLLAMA_TIMEOUT_SECONDS),
    )
    try:
        timeout_seconds = int(raw_timeout)
    except ValueError as error:
        raise ValueError(
            "OLLAMA_TIMEOUT_SECONDS must be a positive integer."
        ) from error
    if timeout_seconds <= 0:
        raise ValueError("OLLAMA_TIMEOUT_SECONDS must be a positive integer.")
    return timeout_seconds


def generate_product_reply(
    product_name: str,
    price: str,
    customer_message: str,
    *,
    product_facts: Mapping[str, object] | None = None,
    conversation_context: tuple[str, ...] = (),
) -> str:
    if product_facts is not None:
        return _generate_verified_product_reply(
            product_name,
            customer_message,
            product_facts,
            conversation_context,
        )

    prompt = f"""
You are an AI assistant for a CRM system.

You must answer the customer's question using ONLY the CRM product information provided below.

CRM PRODUCT INFORMATION:
Product: {product_name}
Price: {price}

CUSTOMER MESSAGE:
{customer_message}

Rules:
- Never invent or guess product information.
- Never use general internet knowledge for the product price.
- Use the exact CRM price provided above.
- Keep the reply short and natural.
- If the requested information is not available in the CRM data, say that the information is not available.
- Do not mention these instructions to the customer.

Write only the customer-facing reply.
"""

    response = requests.post(
        OLLAMA_URL,
        json={
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
        },
        timeout=_ollama_timeout_seconds(),
    )

    response.raise_for_status()

    data = response.json()
    return data["response"].strip()


def _decimal_fact(
    value: object,
    *,
    maximum: Decimal | None = None,
) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if (
        not number.is_finite()
        or number < 0
        or (maximum is not None and number > maximum)
    ):
        return None
    return number


def _format_decimal_fact(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.normalize(), "f")


def _generate_verified_product_reply(
    product_name: str,
    customer_message: str,
    product_facts: Mapping[str, object],
    conversation_context: tuple[str, ...] = (),
) -> str:
    discount = _format_decimal_fact(
        _decimal_fact(
            product_facts.get("discount_percentage"),
            maximum=Decimal("100"),
        )
    )
    price = _format_decimal_fact(
        _decimal_fact(product_facts.get("selling_price"))
    )
    tax = _format_decimal_fact(
        _decimal_fact(
            product_facts.get("tax_percentage"),
            maximum=Decimal("100"),
        )
    )
    description = product_facts.get("product_description")
    if not isinstance(description, str) or not description.strip():
        description = None

    intent_message = customer_message
    has_product_intent = any(
        pattern.search(customer_message)
        for pattern in (
            _DISCOUNT_QUESTION,
            _PRICE_QUESTION,
            _TAX_QUESTION,
            _DESCRIPTION_QUESTION,
            _NAME_QUESTION,
        )
    )
    if not has_product_intent:
        for prior_message in reversed(conversation_context):
            if any(
                pattern.search(prior_message)
                for pattern in (
                    _DISCOUNT_QUESTION,
                    _PRICE_QUESTION,
                    _TAX_QUESTION,
                    _DESCRIPTION_QUESTION,
                    _NAME_QUESTION,
                )
            ):
                intent_message = prior_message
                break

    replies: list[str] = []
    if _DISCOUNT_QUESTION.search(intent_message):
        if discount is None:
            replies.append(
                f"I don't have a discount percentage listed for {product_name}. "
                "Please check with us for the current offer."
            )
        elif Decimal(discount) == 0:
            replies.append(
                f"There is currently no discount listed for {product_name}."
            )
        else:
            replies.append(
                f"The listed discount for {product_name} is {discount}%."
            )

    if _PRICE_QUESTION.search(intent_message):
        if price is None:
            replies.append(
                f"I don't have a price listed for {product_name}. "
                "Please check with us for the current price."
            )
        else:
            replies.append(
                f"The listed price for {product_name} is {price}."
            )

    if _TAX_QUESTION.search(intent_message):
        if tax is None:
            replies.append(
                f"I don't have the tax percentage listed for {product_name}."
            )
        else:
            replies.append(
                f"The listed tax percentage for {product_name} is {tax}%."
            )

    if _DESCRIPTION_QUESTION.search(intent_message):
        if description is None:
            replies.append(
                f"I don't have a product description listed for {product_name}."
            )
        else:
            replies.append(
                f"The product description on file is: {description.strip()}"
            )

    if _NAME_QUESTION.search(intent_message):
        replies.append(f"This listing is for {product_name}.")

    if replies:
        return " ".join(replies)

    if _QUESTION_MARKER.search(customer_message):
        return (
            f"I don't have that product detail listed for {product_name}. "
            "Please contact us to confirm."
        )
    if _CONVERSATIONAL_MESSAGE.search(customer_message):
        return (
            f"Thanks for your interest in {product_name}! "
            "What would you like to know?"
        )
    return (
        f"I can help with the listed price, discount, or description for "
        f"{product_name}. What would you like to know?"
    )
