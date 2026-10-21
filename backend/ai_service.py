import requests


OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3.2:1b"


def generate_product_reply(
    product_name: str,
    price: str,
    customer_message: str,
) -> str:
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
        timeout=120,
    )

    response.raise_for_status()

    data = response.json()
    return data["response"].strip()
