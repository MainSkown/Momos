<template>
  <Dialog v-model:visible="visible" :title="$t('models.add_title')">
    <div class="column gap-low add-model-body">
      <div class="row gap-low">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          class="button border add-model-tab"
          :class="{ 'is-active': activeTab === tab.id }"
          :data-tab="tab.id"
          @click="selectTab(tab.id)"
        >
          {{ $t(tab.labelKey) }}
        </button>
      </div>

      <div v-if="activeTab === 'ollama'" class="column gap-low add-model-panel">
        <label class="text-bold" for="add-model-pull-name">{{ $t("models.add_ollama_name_label") }}</label>
        <input
          id="add-model-pull-name"
          v-model="pullName"
          class="input-field border full-width add-model-pull-input"
          :placeholder="$t('models.add_ollama_name_placeholder')"
          spellcheck="false"
          @input="error = null"
          @keydown.enter="pull"
        />
        <span class="add-model-hint">{{ $t("models.add_ollama_hint") }}</span>
        <a
          class="add-model-library-link"
          href="https://ollama.com/library"
          target="_blank"
          rel="noopener noreferrer"
        >
          {{ $t("models.add_ollama_library_link") }}
        </a>
        <span v-if="error" class="text-red add-model-error">{{ error }}</span>
        <button
          type="button"
          class="button border add-model-pull"
          :disabled="!canPull"
          :aria-busy="pending === 'pull' ? 'true' : undefined"
          @click="pull"
        >
          {{ $t(pending === "pull" ? "models.add_pulling" : "models.add_pull") }}
        </button>
      </div>

      <div v-else class="column gap-low add-model-panel">
        <div class="row gap-low add-model-files-header">
          <span class="text-bold truncate-text">
            {{
              weights
                ? $t("models.add_local_files_label", { directory: weights.directory })
                : $t("models.add_local_files_heading")
            }}
          </span>
          <button
            type="button"
            class="button border add-model-refresh"
            :aria-label="$t('models.add_local_refresh')"
            :title="$t('models.add_local_refresh')"
            :disabled="weightsLoading"
            @click="loadWeights"
          >
            <span class="material-icons-outlined">refresh</span>
          </button>
        </div>

        <span v-if="weightsLoading" class="add-model-hint">{{ $t("models.add_local_loading") }}</span>
        <div v-else-if="weightsError" class="row gap-low add-model-load-error">
          <span class="text-red">{{ $t("models.add_local_load_error") }}</span>
          <button type="button" class="button border add-model-retry" @click="loadWeights">
            {{ $t("models.add_local_retry") }}
          </button>
        </div>
        <span v-else-if="weights && weights.files.length === 0" class="add-model-hint add-model-empty">
          {{ $t("models.add_local_empty", { directory: weights.directory }) }}
        </span>
        <div v-else-if="weights" class="column scrollable-panel add-model-file-list">
          <button
            v-for="file in weights.files"
            :key="file.filename"
            type="button"
            class="button border add-model-file"
            :class="{ 'is-active': selectedFile === file.filename }"
            @click="selectFile(file.filename)"
          >
            <span class="truncate-text add-model-file-name" :title="file.filename">{{ file.filename }}</span>
            <span class="add-model-file-size">
              {{ $t("models.add_local_file_size", { size: file.size_gb.toFixed(1) }) }}
            </span>
          </button>
        </div>

        <template v-if="hasFiles">
          <label class="text-bold" for="add-model-import-name">{{ $t("models.add_local_name_label") }}</label>
          <input
            id="add-model-import-name"
            v-model="importName"
            class="input-field border full-width add-model-import-input"
            :placeholder="$t('models.add_local_name_placeholder')"
            spellcheck="false"
            @input="error = null"
            @keydown.enter="importSelectedFile"
          />
          <span class="add-model-hint">{{ $t("models.add_local_hint") }}</span>
          <span v-if="error" class="text-red add-model-error">{{ error }}</span>
          <button
            type="button"
            class="button border add-model-import"
            :disabled="!canImport"
            :aria-busy="pending === 'import' ? 'true' : undefined"
            @click="importSelectedFile"
          >
            {{ $t(pending === "import" ? "models.add_importing" : "models.add_import") }}
          </button>
        </template>
      </div>
    </div>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { getLocalWeights } from "@/api";
import type { LocalWeightsList } from "@/api/types.gen";
import Dialog from "@/components/reusable/Dialog.vue";
import { useMomosStore } from "@/store/momos_store";

type TabId = "ollama" | "local";
type PendingAction = "pull" | "import";

const tabs: { id: TabId; labelKey: string }[] = [
  { id: "ollama", labelKey: "models.add_tab_ollama" },
  { id: "local", labelKey: "models.add_tab_local" },
];

const visible = defineModel<boolean>("visible", { default: false });

const emits = defineEmits<{
  queued: [modelName: string];
}>();

const store = useMomosStore();
const { t: $t } = useI18n();

const activeTab = ref<TabId>("ollama");
const pullName = ref("");
const importName = ref("");
const selectedFile = ref<string | null>(null);
const error = ref<string | null>(null);
// Tracks which action is in flight so the other tab's button is not labelled busy.
const pending = ref<PendingAction | null>(null);
const busy = computed(() => pending.value !== null);

const weights = ref<LocalWeightsList | null>(null);
const weightsLoading = ref(false);
const weightsError = ref(false);

const hasFiles = computed(
  () =>
    weights.value !== null &&
    weights.value.files.length > 0 &&
    !weightsLoading.value &&
    !weightsError.value,
);
const canPull = computed(() => pullName.value.trim().length > 0 && !busy.value);
const canImport = computed(
  () => selectedFile.value !== null && importName.value.trim().length > 0 && !busy.value,
);

function resetState() {
  activeTab.value = "ollama";
  pullName.value = "";
  importName.value = "";
  selectedFile.value = null;
  error.value = null;
  pending.value = null;
  weights.value = null;
  weightsError.value = false;
}

watch(visible, (isOpen) => {
  if (isOpen) resetState();
});

function selectTab(tab: TabId) {
  activeTab.value = tab;
  error.value = null;
  if (tab === "local" && weights.value === null && !weightsLoading.value) {
    void loadWeights();
  }
}

async function loadWeights() {
  weightsLoading.value = true;
  weightsError.value = false;
  try {
    const result = await getLocalWeights();
    if (result.error || result.data === undefined) {
      weightsError.value = true;
      return;
    }
    weights.value = result.data;
    if (!result.data.files.some((file) => file.filename === selectedFile.value)) {
      selectedFile.value = null;
    }
  } catch (loadError) {
    console.error("Failed to load local weights:", loadError);
    weightsError.value = true;
  } finally {
    weightsLoading.value = false;
  }
}

function suggestedModelName(filename: string): string {
  return filename.replace(/\.gguf$/i, "").replace(/\s+/g, "-");
}

// Overwrites whatever name was typed: a new file is a new model, and a stale
// name from the previous file would silently import under the wrong name.
function selectFile(filename: string) {
  selectedFile.value = filename;
  importName.value = suggestedModelName(filename);
  error.value = null;
}

async function submit(kind: PendingAction, action: () => Promise<string>) {
  pending.value = kind;
  error.value = null;
  try {
    const queuedName = await action();
    emits("queued", queuedName);
    visible.value = false;
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : $t("models.add_failed");
  } finally {
    pending.value = null;
  }
}

function pull() {
  if (!canPull.value) return;
  return submit("pull", () => store.downloadModel(pullName.value.trim()));
}

function importSelectedFile() {
  if (!canImport.value) return;
  const filename = selectedFile.value!;
  return submit("import", () => store.importModel(importName.value.trim(), filename));
}
</script>

<style scoped lang="css">
.add-model-body {
  width: min(560px, 85vw);
  min-height: 440px;
}

.add-model-panel {
  flex: 1;
}

.add-model-tab {
  flex: 1;
  padding: 6px 10px;
}

.add-model-pull,
.add-model-import {
  padding: 6px 10px;
  margin-top: auto;
}

/* The global .button.is-active:hover keeps the active red background but
   switches the text to red too, which makes a hovered active tab or row
   unreadable. Scoped here so other screens keep their current look. */
.add-model-tab.is-active:hover,
.add-model-file.is-active:hover {
  color: var(--text-white);
}

.add-model-hint {
  opacity: 0.7;
  font-size: 0.85rem;
}

.add-model-files-header {
  align-items: center;
  justify-content: space-between;
}

.add-model-refresh {
  flex-shrink: 0;
  padding: 2px;
}

.add-model-load-error {
  align-items: center;
  justify-content: space-between;
}

.add-model-file-list {
  max-height: 240px;
  gap: 4px;
}

.add-model-file {
  justify-content: space-between;
  gap: 10px;
  padding: 6px 10px;
  text-align: left;
}

.add-model-file-name {
  min-width: 0;
}

.add-model-file-size {
  flex-shrink: 0;
  opacity: 0.7;
  font-size: 0.85rem;
}
</style>
