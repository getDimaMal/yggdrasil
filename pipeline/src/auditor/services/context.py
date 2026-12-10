"""Bind application operations to the trusted execution context."""
from auditor.models.context import ExecutionContext
from auditor.models.integrity import require
def require_execution_context(context, store):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(store.configuration == context.storage, "execution_storage_binding")
    return context
