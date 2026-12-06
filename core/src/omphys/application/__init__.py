"""Application layer: use cases and ports.

Use cases orchestrate the domain. Ports are abstract interfaces
(``typing.Protocol``) implemented by adapters in ``omphys.infrastructure``.
This layer never imports the infrastructure or the interfaces.
"""
