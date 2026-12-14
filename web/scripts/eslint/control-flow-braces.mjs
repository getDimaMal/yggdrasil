const guardStatements = new Set([
    "ReturnStatement",
    "ContinueStatement",
    "BreakStatement",
    "ThrowStatement",
]);

export default {
    meta: {
        type: "suggestion",
        schema: [],
        messages: {
            braces: "Use braces except for standalone, single-line return, continue, break or throw guards.",
        },
    },
    create(context) {
        function requireBlock(statement) {
            if (statement.type !== "BlockStatement") {
                context.report({node: statement, messageId: "braces"});
            }
        }

        return {
            IfStatement(node) {
                const isElseIf = node.parent.type === "IfStatement" && node.parent.alternate === node;
                const isGuard =
                    !isElseIf &&
                    !node.alternate &&
                    guardStatements.has(node.consequent.type) &&
                    node.loc.start.line === node.loc.end.line;

                if (!isGuard) {
                    requireBlock(node.consequent);
                }
                if (node.alternate && node.alternate.type !== "IfStatement") {
                    requireBlock(node.alternate);
                }
            },
            ":matches(ForStatement, ForInStatement, ForOfStatement, WhileStatement, DoWhileStatement)"(
                node,
            ) {
                requireBlock(node.body);
            },
        };
    },
};
