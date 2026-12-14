# Roop worker rules

- bool is not an int: bool is a subclass of int, so reject bool when the spec requires an int.
- Raise only the exception types named in the spec.
