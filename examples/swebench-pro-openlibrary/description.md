# Retrieve values from Wikidata statements

`WikidataEntity` stores property statements but does not expose a safe way to
retrieve all values for one property.

Add a `get_statement_values(property_id)` method to `WikidataEntity` in
`openlibrary/core/wikidata.py`. It must return the string found at
`value.content` for each valid statement in its original order. Skip malformed
entries and entries whose content is empty or is not a string. Return an empty
list when the property is absent or has no usable values. Update the
`statements` annotation so it represents property IDs mapped to lists of
structured statement objects.

Keep the existing Wikidata behavior working.
