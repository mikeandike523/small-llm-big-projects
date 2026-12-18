"""Every error the JSON editor engine can raise.

JsonEditError
├── JsonEditArgsError          the command line is malformed
│   ├── UnknownActionError     missing or unrecognized action
│   └── InvalidArgumentsError  flags missing, unexpected or out of order
├── InvalidPathError           the path's syntax is wrong
├── InvalidJsonValueError      a value looks like JSON but doesn't parse
├── InvalidJsonDocumentError   the text being edited is not JSON
├── PathNotFoundError          a key or index on the path doesn't exist
└── NotAContainerError         the path goes through a string, number, etc.
"""


class JsonEditError(Exception):
    """Base class; messages are written for the end user."""


class JsonEditArgsError(JsonEditError):
    """Base class for errors in how the command was written."""


class UnknownActionError(JsonEditArgsError): ...


class InvalidArgumentsError(JsonEditArgsError): ...


class InvalidPathError(JsonEditError): ...


class InvalidJsonValueError(JsonEditError): ...


class InvalidJsonDocumentError(JsonEditError): ...


class PathNotFoundError(JsonEditError): ...


class NotAContainerError(JsonEditError): ...
