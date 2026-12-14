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
        messages: {braces: "Use braces except for standalone, single-line flow-control guards."},
    },
    create(context) {
        function requireBlock(statement) {
            if (statement.type !== "BlockStatement") {
                context.report({node: statement, messageId: "braces"});
            }
        }

        function checkLoop(node) {
            requireBlock(node.body);
        }

        return {
            IfStatement(node) {
                const parent = node.parent;
                const isElseIf = parent.type === "IfStatement" && parent.alternate === node;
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
            ForStatement: checkLoop,
            ForInStatement: checkLoop,
            ForOfStatement: checkLoop,
            WhileStatement: checkLoop,
            DoWhileStatement: checkLoop,
        };
    },
};
