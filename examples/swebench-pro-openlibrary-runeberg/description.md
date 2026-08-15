# Expose Project Runeberg identifiers in work metadata

Open Library supports multiple external book providers, but work metadata does
not expose identifiers from Project Runeberg.

Add an `id_project_runeberg` field to the work metadata returned by the
work-search path. The field must always be present as a list of strings. When a
work has no Project Runeberg identifiers, return an empty list so the response
shape remains predictable and consistent with the existing provider fields.

Keep the existing work-search behavior working.
