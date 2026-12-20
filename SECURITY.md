# Security policy

FlowDraft is a single-user design tool. Its HTTP, file and MCP interfaces trust the caller and can access local project files and invoke paid model services. Bind to `127.0.0.1` for personal use. Do not expose the service, the development server or Docker host networking to untrusted networks.

Keep credentials outside the checkout. Configure trusted endpoints on the host and use separate credentials for image and language models. Review exported files and screenshots before sharing them.

Report vulnerabilities privately via [GitHub Security Advisories](https://github.com/aigotowork/flowdraft/security/advisories/new). Include the affected revision and a minimal reproduction without real keys, project files or personal data. Security fixes target the latest `main` branch.
