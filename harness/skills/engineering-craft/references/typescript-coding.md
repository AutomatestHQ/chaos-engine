# TypeScript Coding Standards (Strict Automation & Apps)

Load when writing TypeScript tests (Playwright, Vitest, Jest), Node CLIs, or shared libraries.

## 1. Compiler & Lint Baseline

Pin strict compiler options in `tsconfig.json`:

```json
{
  "compilerOptions": {
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "exactOptionalPropertyTypes": true,
    "noImplicitOverride": true,
    "moduleResolution": "bundler"
  }
}
```

- Enforce `@typescript-eslint/no-floating-promises` and `@typescript-eslint/await-thenable`: unawaited Playwright `click()` / `expect()` calls pass silently until the runner tears down the context.
- Never suppress type errors with `as any` or `@ts-ignore`—use `unknown` + narrowing guards instead.

## 2. Types, Runtime Validation & Async Patterns

- **Discriminated unions** over boolean flag bags (`{ kind: 'oauth'; token: string } | { kind: 'apiKey'; key: string }`).
- **Runtime boundary validation:** parse external JSON test data, env config, and HTTP responses through `zod` or `ajv` (`Schema.parse(raw)`) so corrupt fixtures fail with exact field paths.
- Prefer `async`/`await` + `Promise.all` for independent setup requests; never use raw `.then()` chains inside specs or `setTimeout` sleeps.

## 3. Typed Playwright Fixture Pattern

Extend `@playwright/test` via `test.extend<MyFixtures>(...)` so typed component objects and seeded API state receive strict cleanup guarantees cleanly:

```ts
export const test = base.extend<{ checkoutPage: CheckoutPage }>({
  checkoutPage: async ({ page }, use) => {
    await use(new CheckoutPage(page));
  },
});
```

## Linked Skills

- [oop-principles.md](oop-principles.md) | [playwright.md](../../test-engineering/references/playwright.md) | [json-test-data.md](../../test-engineering/references/json-test-data.md)
