target "orchestrator" {
  dockerfile = "Dockerfile.orchestrator"
  context    = "./backend"
  args = {
    PYTHONPATH = "/app"
  }
}
