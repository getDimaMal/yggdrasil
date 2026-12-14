"""Preserve the protected workflow's reviewed runner entry point."""

from runner_controller import cli
from runner_controller import compose_workflow as compose_workflow
from runner_controller import main as main
from runner_controller import read_activation as read_activation
from runner_controller import workflow_preflight as workflow_preflight

if __name__ == "__main__":
    cli()
