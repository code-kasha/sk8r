# Licensing decision for sk8r 2.0

The [sk8r 1.x line](https://github.com/code-kasha/sk8r-1.x/blob/main/LICENSE) uses MIT. The 2.0 core adopted [Apache-2.0 starting with v0.1.0](https://github.com/code-kasha/sk8r/blob/v0.1.0/LICENSE).

The core is shared infrastructure for packages, client adapters, and contributors. Apache-2.0 supplies an explicit patent grant for claims within the scope of section 3 and default terms for submissions under section 5. That gives contributors and adopters published terms for contributions to the shared core. [Apache-2.0 license text](https://www.apache.org/licenses/LICENSE-2.0)

Section 4(d) requires preservation of applicable attribution when an upstream Apache-licensed work includes a NOTICE. A root NOTICE is unnecessary solely because sk8r uses Apache-2.0. Keep the root LICENSE and check the source and wheel for attribution obligations before shipping v0.2.0, especially if they incorporate new third-party material. [Apache-2.0, section 4](https://www.apache.org/licenses/LICENSE-2.0)
