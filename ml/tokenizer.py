import re
from sideAdditions.forbiddenWords import FORBIDDEN_WORDS
TOKEN_PATTERN = re.compile(r"[а-яa-z0-9]+")

def tokenize(text: str) -> list[str]:
    text = text.lower().replace("ё", "е")

    return TOKEN_PATTERN.findall(text)


def normalize(text: str) -> str:
    tokens = tokenize(text)

    filtered_tokens = [
        token for token in tokens
        if token not in FORBIDDEN_WORDS
    ]

    return " ".join(filtered_tokens)
def contains_swear(text: str) -> bool:
    tokens = tokenize(text)
    return any(token in FORBIDDEN_WORDS for token in tokens)


if __name__ == "__main__":
    message = "ГДЕ МОЙ ЗАКАЗ ЖОПА!!!!! 1213"

    print("Tokens:", tokenize(message))
    print("Normalized:", normalize(message))
    print(f"Contains profanity: {contains_swear(message)}")