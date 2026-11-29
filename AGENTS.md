# Pomexa Engine development boundaries

- Work in stages and keep a working local Git checkpoint with factual test reports.
- Never stop or modify a separate live station, its music, web server, domains,
  services, configuration or deployment files. New tests use their own project,
  directories, ports, network and synthetic audio. Public switching needs a
  separate explicit owner instruction.
- Do not publish a repository, image, website or station without the owner's
  explicit authorization. Do not use paid APIs.
- Keep secrets, music, station art, runtime data and private infrastructure
  reports out of Git. The ignored private/site/data folders are not source assets.
- Default host publication is loopback only. Run containers without root,
  capabilities, host network or a Docker socket mount.
- Audio frame copy and decoded/mixed/re-encoded output are distinct modes.
  Do not claim bit-perfect PCM, sample-gapless playback or an offline guarantee
  from configuration or a server HLS window alone.
- Validate audio changes with real import, frame continuity, decoder and browser
  tests. Compilation is insufficient. Document tested devices and limitations.
- Follow README, architecture, API and backup/update guides. Avoid adding services
  or frontend frameworks without a concrete demonstrated need.
