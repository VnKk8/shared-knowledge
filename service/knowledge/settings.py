"""Everything that comes from the environment."""
from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    db_host: str
    db_port: int
    db_name: str
    service_password: str = field(repr=False)
    mem0_password: str = field(repr=False)
    embedding_url: str
    embedding_model: str
    embedding_key: str = field(repr=False)
    embedding_size: int
    # Below both of them an entry is not shown. 0 is off, until it is measured what fits.
    min_similarity: float
    min_words: float


def load(env: Mapping[str, str]) -> Settings:
    def need(name: str) -> str:
        if not env.get(name):
            raise ValueError(f"{name} is not set")
        return env[name]

    def number(name: str, default: str, kind=int):
        try:
            return kind(env.get(name) or default)
        except ValueError:
            raise ValueError(f"{name} has to be a number") from None

    min_similarity, min_words = number("KNOWLEDGE_MIN_SIMILARITY", "0", float), number("KNOWLEDGE_MIN_WORDS", "0", float)
    if bool(min_similarity) != bool(min_words):
        raise ValueError("set both KNOWLEDGE_MIN_SIMILARITY and KNOWLEDGE_MIN_WORDS or none of them, one alone lets everything through")
    return Settings(
        db_host=need("KNOWLEDGE_DB_HOST"),
        db_port=number("KNOWLEDGE_DB_PORT", "5432"),
        db_name=env.get("KNOWLEDGE_DB_NAME") or "knowledge",
        service_password=need("KNOWLEDGE_SERVICE_PASSWORD"),
        mem0_password=need("KNOWLEDGE_MEM0_PASSWORD"),
        embedding_url=need("EMBEDDING_URL").rstrip("/").removesuffix("/embeddings"),
        embedding_model=env.get("EMBEDDING_MODEL") or "embedding",
        embedding_key=env.get("EMBEDDING_API_KEY") or "none",
        embedding_size=number("EMBEDDING_SIZE", "1024"),
        min_similarity=min_similarity,
        min_words=min_words,
    )
