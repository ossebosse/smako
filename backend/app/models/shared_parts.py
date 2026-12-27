"""One object per equal immutable part of the products in a price list.

A municipality's list repeats the same facts for every shop that sells an item:
132 510 Stockholm products held 15 125 different sources and 10 692 different
offers, each stored once per product (2026-12-27). ``SharedParts`` lets equal
parts be the same object while a list is read or built. Products themselves
are never merged, and neither is anything that can be changed: lists and dicts
stay each product's own (the immutable rows inside a list are shared).

Values count as equal only when they are indistinguishable: same type, same
supplied fields, same text form for decimals and times (1.0 and 1.00, or two
time zones for one instant, stay apart).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from app.models.compact import CompactFrozenModel, _FrozenSupplied
from pydantic import BaseModel

_AS_TEXT = (datetime, date, Decimal)


class SharedParts:
    """Lives as long as one list is read or built; the products keep the parts."""

    def __init__(self) -> None:
        # The kept parts also keep every id used in a key alive.
        self._parts: dict = {}

    def adopt[Model: BaseModel](self, model: Model) -> Model:
        """The same model, its equal immutable parts replaced by shared ones."""
        if type(model).model_config.get("frozen") is True:
            self._share_values(model)
        return model

    def _share_values(self, model: BaseModel) -> None:
        values = model.__dict__
        for name, value in values.items():
            if value is None or value is True or value is False:
                continue
            shared = self._value(value)
            if shared is not value:
                values[name] = shared  # equal, so the frozen model is unchanged

    def _value(self, value):
        kind = type(value)
        if kind is str:
            return self._parts.setdefault(value, value)
        if kind is float:
            # 0.0 equals -0.0; every other equal pair of floats is identical.
            return self._parts.setdefault((float, value), value) if value else value
        if kind in _AS_TEXT:
            return self._parts.setdefault((kind, repr(value)), value)
        if kind is tuple:
            shared = tuple(self._value(item) for item in value)
            return self._parts.setdefault((tuple, *map(id, shared)), shared) if shared else value
        if kind is list:
            for position, item in enumerate(value):
                value[position] = self._value(item)
            return value
        if isinstance(value, BaseModel):
            return self._model(value)
        return value

    def _model(self, model: BaseModel) -> BaseModel:
        cls = type(model)
        fields = model.__pydantic_fields_set__
        if (cls.model_config.get("frozen") is not True or model.__pydantic_extra__
                or model.__pydantic_private__):
            return model
        self._share_values(model)
        if isinstance(model, CompactFrozenModel) and type(fields) is not _FrozenSupplied:
            return model  # its metadata has been handed out and may be changed
        # A list or dict inside has its own id, so such a model is never merged.
        key = (cls, frozenset(fields), *map(id, model.__dict__.values()))
        return self._parts.setdefault(key, model)
