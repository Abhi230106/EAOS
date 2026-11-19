import os

class Config:
    HOST: str = os.getenv("EAOS_HOST", "0.0.0.0")
    PORT: int = int(os.getenv("EAOS_PORT", "8000"))
    
    # Agent Selection Policy Weights (Default: 40% Cap, 25% Rel, 15% Avail, 20% Perf)
    WEIGHT_CAPABILITY: float = float(os.getenv("WEIGHT_CAPABILITY", "0.40"))
    WEIGHT_RELIABILITY: float = float(os.getenv("WEIGHT_RELIABILITY", "0.25"))
    WEIGHT_AVAILABILITY: float = float(os.getenv("WEIGHT_AVAILABILITY", "0.15"))
    WEIGHT_PERFORMANCE: float = float(os.getenv("WEIGHT_PERFORMANCE", "0.20"))

    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://localhost:8000"
    ]

settings = Config()
