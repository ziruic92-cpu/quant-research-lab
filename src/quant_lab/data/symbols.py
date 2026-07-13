from __future__ import annotations


class SymbolMappingError(ValueError):
    """Raised when an internal symbol cannot be mapped unambiguously."""


class SymbolMapper:
    """Central mapping between internal and provider-specific CN ETF codes."""

    @staticmethod
    def to_tushare(symbol: str, market: str = "CN") -> str:
        code = str(symbol).strip()
        if market != "CN" or len(code) != 6 or not code.isdigit():
            raise SymbolMappingError(f"unsupported CN ETF symbol: {symbol!r}")
        if code.startswith(("5", "6")):
            return f"{code}.SH"
        if code.startswith(("1", "0")):
            return f"{code}.SZ"
        raise SymbolMappingError(f"cannot infer exchange for ETF symbol={code}")

    @staticmethod
    def to_tdxquant(symbol: str, market: str = "CN") -> str:
        return SymbolMapper.to_tushare(symbol, market)

    @staticmethod
    def from_tushare(provider_symbol: str) -> str:
        value = str(provider_symbol).strip().upper()
        if len(value) != 9 or value[6:] not in {".SH", ".SZ"} or not value[:6].isdigit():
            raise SymbolMappingError(f"invalid Tushare symbol: {provider_symbol!r}")
        return value[:6]
