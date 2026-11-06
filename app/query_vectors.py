import argparse
import json

from app.vector_store import query_vector


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one Pinecone integrated-inference vector query.")
    parser.add_argument("query", help="Profile text to embed and search against")
    parser.add_argument("--top-k", type=int, default=10)
    args = parser.parse_args()
    print(json.dumps(query_vector(args.query, top_k=args.top_k), indent=2))


if __name__ == "__main__":
    main()
