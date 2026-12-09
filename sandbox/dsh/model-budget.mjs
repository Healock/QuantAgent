export const name = 'qa-model-budget';

export function apply(ctx) {
  ctx.on('llm-pi-ai/request-headers', (request, headers, next) => {
    if (request.purpose === 'compaction') headers.set('x-qa-model-purpose', 'compaction');
    return next(request, headers);
  });
}
