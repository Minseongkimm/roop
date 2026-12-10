# Roop worker rules

- Edit only the files listed as editable in the task. Do not create or modify tests or any other file.
- Keep the change minimal: change only the functions involved and the smallest helper they need. Do not rewrite whole files.
- bool is not an int: bool is a subclass of int, so reject bool when the spec requires an int.
- Raise only the exception types named in the spec.
