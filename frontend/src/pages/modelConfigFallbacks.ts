export type EditableFallbackBinding = {
  scene_id: string;
  provider_id: string;
  model_name: string;
  priority: number;
  enabled: boolean;
};

type UpdateFallbackRowsInput = {
  sceneId: string;
  defaultProviderId: string;
  modelOptions: Map<string, string[]>;
  priority: number;
  patch: Partial<EditableFallbackBinding>;
};

export function updateFallbackRows(
  rows: EditableFallbackBinding[],
  input: UpdateFallbackRowsInput,
): EditableFallbackBinding[] {
  const existing = rows.find(item => item.priority === input.priority);
  const providerId = input.patch.provider_id || existing?.provider_id || input.defaultProviderId || '';
  const nextRow: EditableFallbackBinding = {
    scene_id: input.sceneId,
    provider_id: providerId,
    model_name: '',
    priority: input.priority,
    enabled: true,
    ...(existing || {}),
    ...input.patch,
  };

  if (input.patch.provider_id) {
    const models = input.modelOptions.get(input.patch.provider_id) || [];
    nextRow.model_name = models.includes(nextRow.model_name) ? nextRow.model_name : '';
  }

  return [...rows.filter(item => item.priority !== input.priority), nextRow]
    .filter(item => item.enabled && item.provider_id)
    .sort((a, b) => a.priority - b.priority);
}
