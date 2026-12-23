LEGACY_BOTTLE_OBJECT_TYPES = ('black_box', 'black box')
BOTTLE_OBJECT_TYPES = ('bottle', *LEGACY_BOTTLE_OBJECT_TYPES)


def normalize_object_type(object_type):
    if not isinstance(object_type, str):
        return object_type

    normalized = object_type.strip().lower().replace(' ', '_')
    if normalized == 'black_box':
        return 'bottle'
    return object_type


def display_object_id(object_id):
    if not isinstance(object_id, str):
        return object_id

    prefix, separator, suffix = object_id.rpartition('-')
    if separator and normalize_object_type(prefix) != prefix:
        return f'{normalize_object_type(prefix)}-{suffix}'
    return object_id
