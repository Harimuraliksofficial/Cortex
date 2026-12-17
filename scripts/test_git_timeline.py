"""Check Git isolation and checkpoint evidence using the live demo scenario."""

import asyncio

def main():
    from scripts.demo import run_demo

    result = asyncio.run(run_demo())
    print("Feature recall")
    print(result["context"])
    print("\nMain recall")
    print(result["main"])
    if not result["checks"]["Feature memories isolated from main"] or not result["case"]["Modified file"]:
        raise SystemExit("Git isolation or file capture check failed.")


if __name__ == "__main__":
    main()
