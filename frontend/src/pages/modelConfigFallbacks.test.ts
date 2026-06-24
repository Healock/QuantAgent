import { describe, expect, it } from 'vitest';
import { updateFallbackRows } from './modelConfigFallbacks';

describe('model config fallback editing', () => {
  it('keeps the selected fallback provider while model is still empty', () => {
    const rows = updateFallbackRows([], {
      sceneId: 'real_time_analysis',
      defaultProviderId: 'google',
      modelOptions: new Map([
        ['laozhang', ['gemini-3.5-flash']],
      ]),
      priority: 1,
      patch: { provider_id: 'laozhang' },
    });

    expect(rows).toEqual([
      {
        scene_id: 'real_time_analysis',
        provider_id: 'laozhang',
        model_name: '',
        priority: 1,
        enabled: true,
      },
    ]);
  });

  it('keeps a fallback row when switching to a provider that has not loaded models yet', () => {
    const rows = updateFallbackRows(
      [
        {
          scene_id: 'real_time_analysis',
          provider_id: 'google',
          model_name: 'gemini-3.5-flash',
          priority: 1,
          enabled: true,
        },
      ],
      {
        sceneId: 'real_time_analysis',
        defaultProviderId: 'google',
        modelOptions: new Map(),
        priority: 1,
        patch: { provider_id: 'laozhang' },
      },
    );

    expect(rows[0].provider_id).toBe('laozhang');
    expect(rows[0].model_name).toBe('');
  });
});
