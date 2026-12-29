class DriveError(Exception):
    """A problem worth showing to the person, already worded for them."""

    status = 400


class NotAllowed(DriveError):
    status = 403


class NotFound(DriveError):
    status = 404


class DiskFull(DriveError):
    status = 507
