<template>
  <div class="full-width ai-settings row">
    <div class="column ai-settings-sidebar">
      <button
        v-for="item in staticFilters"
        :key="item.id"
        type="button"
        class="button no-border ai-filter-button"
        :class="{ 'is-active': activeFilter === item.id }"
        :data-filter-id="item.id"
        @click="activeFilter = item.id"
      >
        <span class="ai-filter-label">{{ $t(item.labelKey) }}</span>
        <span class="ai-filter-count">{{ item.count }}</span>
      </button>

      <div class="separator ai-filter-divider" />

      <button
        v-for="item in familyFilters"
        :key="item.id"
        type="button"
        class="button no-border ai-filter-button"
        :class="{ 'is-active': activeFilter === item.id }"
        :data-filter-id="item.id"
        @click="activeFilter = item.id"
      >
        <span class="ai-filter-label">{{ item.label }}</span>
        <span class="ai-filter-count">{{ item.count }}</span>
      </button>
    </div>

    <div class="column full-width ai-settings-main">
      <ConnectionSettings v-if="!props.selectable" />

      <div class="row ai-settings-toolbar">
        <input
          v-model="searchQuery"
          class="input-field border ai-settings-search-input"
          :placeholder="$t('models.search_placeholder')"
        />
        <button
          v-if="!props.selectable"
          type="button"
          class="button border ai-settings-add-model"
          @click="showAddModel = true"
        >
          <span class="material-icons-outlined">add</span>
          {{ $t("models.add_model") }}
        </button>
      </div>

      <div class="scrollable-panel ai-settings-grid-wrapper" style="max-height: 75vh">
        <div v-if="filteredGroups.length === 0" class="ai-settings-empty">
          {{ $t("models.no_search_results") }}
        </div>
        <div v-else class="suggestions-list">
          <AIBox
            v-for="group in filteredGroups"
            :key="group.base_name"
            :variants="group.variants"
            :selected="isGroupSelected(group)"
            :preselected-variant-name="props.selectedModelName"
            @deleted="refreshInstalledModels"
            @download-finished="refreshInstalledModels"
            @select="onSelect"
          />
        </div>
      </div>
    </div>

    <AddModelDialog v-if="!props.selectable" v-model:visible="showAddModel" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { aiModelsManager } from "../tools";
import AIBox from "./AIBox.vue";
import AddModelDialog from "./AddModelDialog.vue";
import ConnectionSettings from "./ConnectionSettings.vue";
import { useMomosStore } from "@/store/momos_store";
import { type OllamaModelData } from "@/api/types.gen";
import { useI18n } from "vue-i18n";

type MergedModel = OllamaModelData & { installed: boolean };
type FilterId = "all" | "installed" | "recommended_agent" | "recommended_parsing" | `family:${string}`;

// Groups quantization variants of the same model (sharing a base_name)
// under one card instead of one card per catalogue row - see
// docs/plans/milestone-3b-model-quantization-selection.md's Q4.
type ModelGroup = {
  base_name: string;
  family: string;
  recommended: MergedModel["recommended"];
  variants: MergedModel[];
};

const props = withDefaults(
  defineProps<{
    selectable?: boolean;
    selectedModelName?: string | null;
  }>(),
  {
    selectable: false,
    selectedModelName: null,
  },
);

const emits = defineEmits<{
  select: [model: OllamaModelData];
}>();

const { t: $t } = useI18n();

const store = useMomosStore();
const searchQuery = ref("");
const showAddModel = ref(false);
const activeFilter = ref<FilterId>("all");

// Merge by name, preferring the catalog (downloadable_models) entry's
// metadata - it carries the `recommended` tag the installed-only entry
// never does - so a model that's both recommended and installed never
// loses that tag just because it's also present in installed_models.
const mergedModels = computed<MergedModel[]>(() => {
  const installedNames = new Set(
    aiModelsManager.installed_models.value.map((model) => model.name),
  );

  const merged: MergedModel[] = aiModelsManager.downloadable_models.value.map((model) => ({
    ...model,
    installed: installedNames.has(model.name),
  }));

  const catalogNames = new Set(merged.map((model) => model.name));
  for (const model of aiModelsManager.installed_models.value) {
    if (!catalogNames.has(model.name)) {
      merged.push({ ...model, installed: true });
    }
  }

  return merged;
});

// One group per base_name: the variant whose own name equals the group's
// base_name is always the pre-existing/default tag (every curated quant
// sibling points its base_name at that original row's name), so it's used
// to identify the default without relying on a quantization label that a
// curated default row may or may not carry. Remaining variants sort by
// size_gb descending (highest quality/largest first, down to the most
// aggressive VRAM reduction).
const groupedModels = computed<ModelGroup[]>(() => {
  const groups = new Map<string, MergedModel[]>();
  for (const model of mergedModels.value) {
    const key = model.base_name ?? model.name;
    const existing = groups.get(key);
    if (existing) {
      existing.push(model);
    } else {
      groups.set(key, [model]);
    }
  }

  return Array.from(groups.entries()).map(([base_name, variants]) => {
    const defaultVariant = variants.find((v) => v.name === base_name) ?? variants[0]!;
    const rest = variants
      .filter((v) => v !== defaultVariant)
      .sort((a, b) => b.size_gb - a.size_gb);

    return {
      base_name,
      family: defaultVariant.family,
      recommended: variants.find((v) => v.recommended)?.recommended ?? null,
      variants: [defaultVariant, ...rest],
    };
  });
});

const families = computed(() =>
  Array.from(new Set(groupedModels.value.map((group) => group.family))).sort((a, b) =>
    a.localeCompare(b),
  ),
);

function groupIsInstalled(group: ModelGroup): boolean {
  return group.variants.some((variant) => variant.installed);
}

const staticFilters = computed(() => [
  {
    id: "all" as FilterId,
    labelKey: "models.all_models",
    count: groupedModels.value.length,
  },
  {
    id: "installed" as FilterId,
    labelKey: "models.installed",
    count: groupedModels.value.filter(groupIsInstalled).length,
  },
  {
    id: "recommended_agent" as FilterId,
    labelKey: "models.recommended_agent",
    count: groupedModels.value.filter((group) => group.recommended === "agent").length,
  },
  {
    id: "recommended_parsing" as FilterId,
    labelKey: "models.recommended_parsing",
    count: groupedModels.value.filter((group) => group.recommended === "parsing").length,
  },
]);

const familyFilters = computed(() =>
  families.value.map((family) => ({
    id: `family:${family}` as FilterId,
    label: family,
    count: groupedModels.value.filter((group) => group.family === family).length,
  })),
);

const filteredGroups = computed<ModelGroup[]>(() => {
  let list = groupedModels.value;

  if (activeFilter.value === "installed") {
    list = list.filter(groupIsInstalled);
  } else if (activeFilter.value === "recommended_agent") {
    list = list.filter((group) => group.recommended === "agent");
  } else if (activeFilter.value === "recommended_parsing") {
    list = list.filter((group) => group.recommended === "parsing");
  } else if (activeFilter.value.startsWith("family:")) {
    const family = activeFilter.value.slice("family:".length);
    list = list.filter((group) => group.family === family);
  }

  const query = searchQuery.value.trim().toLowerCase();
  if (query.length > 0) {
    list = list.filter((group) =>
      group.variants.some((variant) => variant.name.toLowerCase().includes(query)),
    );
  }

  return [...list].sort(
    (a, b) => a.variants[0]!.parameters_size_b - b.variants[0]!.parameters_size_b,
  );
});

function onSelect(model: OllamaModelData) {
  if (props.selectable) {
    emits("select", model);
  }
}

function isGroupSelected(group: ModelGroup): boolean {
  return (
    props.selectable &&
    group.variants.some((variant) => variant.name === props.selectedModelName)
  );
}

async function refreshInstalledModels() {
  await aiModelsManager.refreshInstalledModels();
}

// A model outside the catalogue has no AIBox while it downloads, so AIBox's
// own download-finished event never fires for it.
watch(
  () => store.download_queue.length,
  (length, previousLength) => {
    if (length < previousLength) void refreshInstalledModels();
  },
);

onMounted(async () => {
  await aiModelsManager.initialize();
});
</script>

<style lang="css" scoped>
.ai-settings {
  align-items: stretch;
  gap: 0;
  min-width: 0;
  /* Without this, this row (a plain block child of .settings-content, a
     flex column) only grows as tall as its own content - shorter than the
     dialog's 80vh - so .ai-settings-sidebar's border-right (and anything
     else relying on this row's height) stops partway down instead of
     reaching the dialog's actual bottom edge. */
  flex: 1;
  min-height: 0;
}

.ai-settings-sidebar {
  flex-shrink: 0;
  width: 220px;
  border-right: 2px solid var(--border-primary);
  padding-right: 10px;
  margin-right: 10px;
  gap: 2px;
}

.ai-filter-button {
  justify-content: space-between;
  white-space: nowrap;
  padding: 6px 10px;
}

.ai-filter-label {
  overflow: hidden;
  text-overflow: ellipsis;
}

.ai-filter-count {
  opacity: 0.7;
  font-size: 0.8rem;
  flex-shrink: 0;
  margin-left: 8px;
}

.ai-filter-divider {
  margin-block: 6px;
}

.ai-settings-main {
  min-width: 0;
  min-height: 0;
}

.ai-settings-toolbar {
  gap: 10px;
  align-items: center;
  margin-bottom: 10px;
}

.ai-settings-search-input {
  flex: 1;
  /* Without this the input keeps its intrinsic width and pushes the Add
     model button out of the dialog on narrow windows. */
  min-width: 0;
}

.ai-settings-add-model {
  flex-shrink: 0;
  white-space: nowrap;
}

.ai-settings-empty {
  opacity: 0.7;
  padding: 20px 0;
  text-align: center;
}

.suggestions-list {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 8px;
}

/* Below this width the dialog itself (SettingsDialog's .settings) no
   longer has room for a fixed-width side rail next to the grid - the
   sidebar becomes a horizontally-scrollable chip row instead of
   disappearing or overlapping the model grid. */
@media (max-width: 700px) {
  .ai-settings {
    flex-direction: column;
  }

  .ai-settings-sidebar {
    width: 100%;
    flex-direction: row;
    overflow-x: auto;
    border-right: none;
    border-bottom: 2px solid var(--border-primary);
    padding-right: 0;
    padding-bottom: 8px;
    margin-right: 0;
    margin-bottom: 10px;
  }

  .ai-filter-divider {
    width: 1px;
    height: auto;
    align-self: stretch;
    margin-inline: 4px;
  }
}
</style>
