# application/

The application layer coordinates domain policy through injected ports.
Those contracts belong to the application. Infrastructure implements
them, and the adapters select concrete dependencies at each entry point.
Both sides can read deterministic projections from `measurements`.

Classic use cases plan, validate, repair, render, and export a `TopologyPlan`.
Enterprise use cases compose intent, hardware, topology, configuration,
services, voice, security, control-plane, deployment, observations, and
qualification flows. They sequence contracts and propagate the status
supported by the runtime observations.

The MCP adapter is a caller of this layer. It should not embed planning or
runtime policy that belongs in a use case.
