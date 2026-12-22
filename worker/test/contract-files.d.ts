export interface Contract {
  readonly valid: Record<string, string>;
  readonly invalid: Record<string, string>;
  readonly signatureVectors: string;
}

export function readContract(): Contract;

declare module "vitest" {
  export interface ProvidedContext {
    contract: Contract;
  }
}
