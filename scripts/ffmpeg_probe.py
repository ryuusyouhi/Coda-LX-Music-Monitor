"""Manual, explicitly authorized public media only."""
import argparse
import json
from media_guard import probe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--seconds", type=int, default=5)
    args = parser.parse_args()
    result = probe({"url": args.url, "name": "授权测试"}, args.seconds)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["decode_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
