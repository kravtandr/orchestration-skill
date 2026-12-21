"""One JSON request per process."""
import json
import sys
from decimal import Decimal

from store import execute


def reject_constant(value):
    raise ValueError(value)


def encode(value):
    """Keep JSON decimal numbers exact, including exponents beyond float range."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return "[" + ",".join(map(encode, value)) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(k) + ":" + encode(v)
                              for k, v in value.items()) + "}"
    return json.dumps(value)


def validate(request):
    if not isinstance(request, dict):
        raise ValueError
    op = request.get("op")
    if op == "put":
        if "payload" not in request:
            raise ValueError
        request.setdefault("ready", 0)
        request.setdefault("priority", 0)
        request.setdefault("limit", 3)
        strings, numbers = ("key",), ("ready", "priority", "limit")
    elif op == "claim":
        strings, numbers = (), ("now", "lease")
    elif op in ("finish", "fail"):
        strings, numbers = ("token",), ("id", "now")
        if op == "fail":
            numbers += ("retry_at",)
    elif op == "counts":
        strings, numbers = (), ("now",)
    else:
        raise ValueError

    for field in strings:
        value = request.get(field)
        if not isinstance(value, str) or not value:
            raise ValueError
    for field in numbers:
        value = request.get(field)
        minimum = 1 if field in ("id", "limit", "lease") else -(2**31)
        if type(value) is not int or not minimum <= value < 2**31:
            raise ValueError


def main():
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"),
                             parse_constant=reject_constant, parse_float=Decimal)
        validate(request)
        if request["op"] == "put":
            request["payload"] = encode(request["payload"])
    except (ValueError, RecursionError):
        response = {"error": "invalid"}
    else:
        response = execute(sys.argv[1], request)
        if response.get("job"):
            job = response["job"]
            job["payload"] = json.loads(job["payload"], parse_float=Decimal)
    print(encode(response))


if __name__ == "__main__":
    main()
