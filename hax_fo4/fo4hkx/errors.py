"""Exceptions raised by fo4hkx. Every failure on bad input is an HkxError subclass."""


class HkxError(Exception):
    """Base class for every error this package raises on purpose."""


class NotAPackfileError(HkxError):
    """The bytes are not a Havok binary packfile at all."""


class UnsupportedLayoutError(HkxError):
    """A packfile with another pointer size or byte order, for example a 32-bit export."""


class UnsupportedVersionError(HkxError):
    """A packfile from another Havok version, for example a Skyrim hk_2010 file."""


class TruncatedFileError(HkxError):
    """The file ends before the data its own headers and fixups describe."""


class CorruptFileError(HkxError):
    """The container parses but an object breaks a layout rule."""


class EncodeError(HkxError):
    """The clip cannot be written with the requested options."""
