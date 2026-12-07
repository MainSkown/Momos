<template>
  <div
    class="border ai-box column"
    :class="{ 'is-selected': selected }"
    @click="emits('select', selectedVariant)"
  >
    <button
      v-if="!isBeingDownloaded()"
      class="button action-button"
      :class="selectedVariant.installed ? 'action-button-delete' : 'action-button-add'"
      type="button"
      :aria-label="selectedVariant.installed ? $t('models.delete') : $t('models.install')"
      :title="selectedVariant.installed ? $t('models.delete') : $t('models.install')"
      @click.stop="
        async () => {
          if (!selectedVariant.installed) await store.downloadModel(selectedVariant.name);
          else toDelete = true;
        }
      "
    >
      <span class="material-icons-outlined">
        {{ selectedVariant.installed ? "delete_outline" : "download" }}
      </span>
    </button>
    <span class="text-bold model-name">{{ selectedVariant.name }}</span>
    <div v-if="variants.length > 1" class="quant-picker" @click.stop>
      <button
        v-for="variant in variants"
        :key="variant.name"
        type="button"
        class="button no-border quant-pill"
        :class="{ 'is-active': variant === selectedVariant }"
        @click="selectedVariant = variant"
      >
        {{ variant.quantization ?? $t("models.quantization_default") }} ·
        {{ variant.size_gb.toFixed(1) }}GB
      </button>
    </div>
    <div class="model-meta-group">
      <div class="model-meta-short-row">
        <span class="model-meta model-meta-short"
          >{{ selectedVariant.parameters_size_b.toFixed(1) }}B</span
        >
        <span class="model-meta model-meta-short"
          >{{ selectedVariant.size_gb.toFixed(1) }}GB</span
        >
        <span class="model-meta model-meta-short"
          >{{ selectedVariant.context_window / 1000 }}K</span
        >
        <span
          v-if="selectedVariant.thinking"
          class="model-meta model-meta-short material-icons-outlined"
          >psychology</span
        >
      </div>
      <div class="model-meta-expanded">
        <span class="model-meta model-meta-full"
          >{{ $t("models.parameters") }}: {{ selectedVariant.parameters_size_b.toFixed(1) }}B</span
        >
        <span class="model-meta model-meta-full"
          >{{ $t("models.size") }}: {{ selectedVariant.size_gb.toFixed(1) }}GB</span
        >
        <span class="model-meta model-meta-full"
          >{{ $t("models.context_window") }}: {{ selectedVariant.context_window / 1000 }}K</span
        >
        <span v-if="selectedVariant.thinking" class="model-meta model-meta-full"
          >{{ $t("models.thinking") }}</span
        >
      </div>
      <div v-if="isBeingDownloaded()">
        <progress
          :value="store.getQueueObjectCompletion(selectedVariant.name).completed"
          :max="store.getQueueObjectCompletion(selectedVariant.name).total"
        />
      </div>
    </div>

    <Dialog
      v-if="toDelete"
      :visible="toDelete"
      :title="$t('targets.to_delete')"
      :no-close-button="true"
    >
      <span class="text-center flex-center" style="margin-bottom: 20px">{{
        $t("targets.delete_info")
      }}</span>
      <div class="row flex-center gap-high" style="padding-inline: 10px">
        <button
          class="button border"
          style="flex-grow: 1"
          @click="
            {
              _deleteModel();
              toDelete = false;
            }
          "
        >
          <span>{{ $t("universal.yes") }}</span>
        </button>
        <button
          class="button border"
          style="flex-grow: 1"
          @click="toDelete = false"
        >
          <span>{{ $t("universal.no") }}</span>
        </button>
      </div>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import { type OllamaModelData } from "@/api/types.gen";
import { useMomosStore } from "@/store/momos_store";
import { ref, watch } from "vue";
import Dialog from "../reusable/Dialog.vue";
import { deleteModel } from "@/api";
import { toast } from "vue3-toastify";
import { useI18n } from "vue-i18n";

type InstalledModelData = OllamaModelData & { installed: boolean };

const store = useMomosStore();
const { t: $t } = useI18n();

const toDelete = ref<boolean>(false);

const emits = defineEmits<{
  deleted: [];
  "download-finished": [];
  select: [variant: InstalledModelData];
}>();

const props = withDefaults(
  defineProps<{
    variants: InstalledModelData[];
    selected?: boolean;
    preselectedVariantName?: string | null;
  }>(),
  {
    selected: false,
    preselectedVariantName: null,
  },
);

// variants[0] is always the group's default/pre-existing tag - see
// AISettings.vue's groupedModels, which sorts it first. Preferring a
// variant matching preselectedVariantName lets a dialog that already has
// a project's chosen quantized tag open with that exact variant active,
// instead of always resetting to the default.
const selectedVariant = ref<InstalledModelData>(
  props.variants.find((variant) => variant.name === props.preselectedVariantName) ??
    props.variants[0]!,
);

async function _deleteModel() {
  if (selectedVariant.value.installed) {
    const result = await deleteModel({
      body: { model_name: selectedVariant.value.name },
    });

    if (result.response?.status === 200) {
      toast.success($t("models.deleted"), {
        position: toast.POSITION.TOP_CENTER,
      });
      emits("deleted");
    }
  }
}

function isBeingDownloaded() {
  return store.download_queue.some((q) => q.model_name === selectedVariant.value.name);
}

watch(
  () => isBeingDownloaded(),
  (newVal, oldVal) => {
    if (newVal === false && oldVal === true) {
      emits("download-finished");
    }
  },
);
</script>

<style lang="css" scoped>
.ai-box {
  position: relative;
  padding: 10px;
  gap: 6px;
  justify-content: flex-start;
  transition:
    box-shadow var(--transition-normal),
    transform var(--transition-normal),
    border-color var(--transition-normal),
    background-color var(--transition-normal),
    max-height var(--transition-normal);
  /* Grows to share out whatever width is left in its row (including a lone
     item left on the last, shorter row) instead of shrinking to its own
     content width. */
  flex: 1 1 200px;
  min-width: 160px;
  box-sizing: border-box;
  overflow: hidden;
  transform-origin: center;
  padding-bottom: 10px;
  cursor: pointer;
}

.ai-box.is-selected {
  border-color: var(--active-bg);
  background-color: var(--hover-bg);
  box-shadow: var(--shadow-red-medium);
}

.ai-box:hover {
  transform: translateY(-1px);
  max-height: 220px;
  box-shadow: var(--shadow-red-medium);
  border-color: var(--border-secondary);
  background-color: var(--hover-bg);
  padding-right: 50px;
}

.action-button {
  position: absolute;
  right: 8px;
  bottom: 8px;
  width: 30px;
  height: 30px;
  opacity: 0;
  transform: scale(0.85) translateY(-2px);
  pointer-events: none;
  transition:
    opacity var(--transition-normal),
    transform var(--transition-normal),
    border-color var(--transition-normal),
    background-color var(--transition-normal),
    color var(--transition-normal);
  z-index: 1;
}

.action-button:hover {
  filter: brightness(1.08);
}

.ai-box:hover .action-button {
  opacity: 1;
  transform: scale(1) translateY(0);
  pointer-events: auto;
}

.action-button-add {
  color: var(--status-success);
  border-color: rgba(34, 197, 94, 0.45);
}

.action-button-delete {
  color: var(--status-critical);
  border-color: rgba(219, 18, 18, 0.45);
}

.action-button-add:hover {
  background-color: rgba(34, 197, 94, 0.12);
  border-color: rgba(34, 197, 94, 0.45);
}

.action-button-delete:hover {
  background-color: rgba(219, 18, 18, 0.12);
  border-color: rgba(219, 18, 18, 0.45);
}

.quant-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  cursor: default;
}

.quant-pill {
  padding: 2px 8px;
  font-size: 0.72rem;
  border: 1px solid var(--border-primary);
  border-radius: 999px;
  white-space: nowrap;
}

.quant-pill.is-active {
  border-color: var(--active-bg);
  background-color: var(--hover-bg);
  color: var(--text-white);
}

.model-name {
  display: block;
}

.model-meta-group {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.model-meta-short-row,
.model-meta-expanded {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  transition:
    opacity var(--transition-normal),
    transform var(--transition-normal),
    max-height var(--transition-normal),
    margin-top var(--transition-normal);
  will-change: opacity, transform;
}

.model-meta-short-row {
  opacity: 1;
  transform: translateY(0);
  max-height: 28px;
  overflow: hidden;
}

.model-meta-expanded {
  max-height: 0;
  overflow: hidden;
  margin-top: 0;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  opacity: 0;
  transform: translateY(6px);
  pointer-events: none;
}

.model-meta {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px 6px;
  border: 1px solid var(--border-primary);
  border-radius: 999px;
  font-size: 0.72rem;
  line-height: 1;
  white-space: nowrap;
}

.model-meta-short {
  flex: 0 0 auto;
}

.model-meta-full {
  width: 90%;
  justify-content: flex-start;
}

.ai-box:hover .model-meta-short-row {
  opacity: 0;
  transform: translateY(-4px);
  max-height: 0;
}

.ai-box:hover .model-meta-expanded {
  max-height: 120px;
  margin-top: 2px;
  opacity: 1;
  transform: translateY(0);
  pointer-events: auto;
}
</style>
