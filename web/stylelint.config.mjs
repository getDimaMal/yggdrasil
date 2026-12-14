export default {
    extends: ["stylelint-config-recommended-scss"],
    ignoreFiles: ["dist/**", "coverage/**", "playwright-report/**", "test-results/**"],
    overrides: [
        {
            files: ["**/*.module.scss"],
            rules: {
                "selector-class-pattern": "^[a-z][a-zA-Z0-9]*$",
                "selector-pseudo-class-no-unknown": [
                    true,
                    {ignorePseudoClasses: ["global", "local"]},
                ],
                "property-no-unknown": [true, {ignoreProperties: ["composes"]}],
            },
        },
    ],
};
