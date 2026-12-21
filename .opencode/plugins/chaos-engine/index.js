export async function setup(ctx) {
  return server(ctx);
}
export async function server(input) {
  return { name: "chaos-engine", input: input || {} };
}
