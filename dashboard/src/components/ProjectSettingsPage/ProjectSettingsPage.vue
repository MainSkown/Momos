<template>
  <Teleport v-if="project_settings !== null" to="#context-header-extra">
    <span class="save-status-text" :class="saveStatusClass">{{ saveStatusText }}</span>
  </Teleport>

  <div
    v-if="project_settings !== null"
    class="settings-wrapper column gap-low full-width scrollable-panel"
  >
    <div class="settings-left column gap-mid full-width">
      <div class="row gap-mid settings-cards-row">
        <div class="column gap-mid settings-column-left">
          <div class="border settings-card column">
            <span class="text-red settings-card-title">{{ $t("settings.section_pipeline") }}</span>
            <div class="separator" />

            <div class="column gap-low settings-card-body">
              <div class="field-group">
                <label class="text-bold">{{ $t("settings.pipeline_mode") }}</label>
                <span class="text-gray">{{ $t("settings.pipeline_mode_multi_agent") }}</span>
              </div>
            </div>
          </div>

          <div class="border settings-card column">
            <span class="text-red settings-card-title">{{ $t("settings.section_behavior") }}</span>
            <div class="separator" />

            <div class="column gap-low settings-card-body">
              <div class="field-group">
                <label class="text-bold">{{ $t("settings.should_interrupt") }}</label>
                <div class="row gap-low flex-center">
                  <input
                    v-model="project_settings.should_interrupt"
                    class="checkbox-input"
                    type="checkbox"
                  />
                  <span class="text-gray">{{ $t("settings.enable_interruption") }}</span>
                </div>
              </div>

              <div class="field-group">
                <label class="text-bold">{{ $t("settings.allow_shell") }}</label>
                <div class="row gap-low flex-center">
                  <Tooltip :message="$t('settings.allow_shell_tooltip')">
                    <input
                      v-model="project_settings.allow_shell"
                      class="checkbox-input"
                      type="checkbox"
                      @change="onAllowShellChanged"
                    />
                  </Tooltip>
                  <span class="text-gray">{{ $t("settings.enable_allow_shell") }}</span>
                </div>
              </div>

              <div class="field-group">
                <label class="text-bold">{{ $t("settings.allow_install_packages") }}</label>
                <div class="row gap-low flex-center">
                  <input
                    v-model="project_settings.allow_install_packages"
                    class="checkbox-input"
                    type="checkbox"
                    :disabled="!project_settings.allow_shell"
                  />
                  <span class="text-gray">{{ $t("settings.enable_allow_install_packages") }}</span>
                </div>
              </div>

              <div class="field-group">
                <label class="text-bold">{{ $t("settings.allow_foothold_pentesting") }}</label>
                <div class="row gap-low flex-center">
                  <Tooltip :message="$t('settings.allow_foothold_pentesting_tooltip')">
                    <input
                      v-model="project_settings.allow_foothold_pentesting"
                      class="checkbox-input"
                      type="checkbox"
                    />
                  </Tooltip>
                  <span class="text-gray">{{ $t("settings.enable_allow_foothold_pentesting") }}</span>
                </div>
              </div>

              <div class="field-group">
                <label class="text-bold">{{ $t("settings.choose_tools") }}</label>
                <button
                  type="button"
                  class="button border full-width model-select-button"
                  :disabled="isScanRunning"
                  @click="showToolsDialog = true"
                >
                  {{ $t("settings.choose_tools") }}
                </button>
              </div>
            </div>
          </div>

          <div class="border settings-card column">
            <span class="text-red settings-card-title">{{ $t("project.scope_dialog_title") }}</span>
            <div class="separator" />

            <div class="column gap-low settings-card-body">
              <div class="field-group">
                <label class="text-bold">{{ $t("project.acknowledgment_status") }}</label>
                <span
                  v-if="scopeAcknowledged !== null"
                  class="scope-status-badge"
                  :class="scopeAcknowledged ? 'text-active' : 'text-inactive'"
                >
                  {{
                    scopeAcknowledged
                      ? $t("project.acknowledged")
                      : $t("project.needs_reacknowledgment")
                  }}
                </span>
                <span v-else class="text-gray scope-status-badge">
                  {{ $t("project.acknowledgment_status_loading") }}
                </span>
                <button
                  type="button"
                  class="button border full-width open-scope-dialog-button"
                  @click="showScopeDialog = true"
                >
                  {{ $t("project.scope_dialog_title") }}
                </button>
              </div>
            </div>
          </div>

          <div class="border-red settings-card column">
            <span class="text-red settings-card-title">{{ $t("settings.section_danger_zone") }}</span>
            <div class="separator" />

            <div class="column gap-low settings-card-body">
              <button
                @click="showDeleteDialog = true"
                class="button border delete-button full-width"
                :disabled="isDeleting"
              >
                {{ isDeleting ? $t("project.deleting") : $t("project.delete") }}
              </button>
            </div>
          </div>
        </div>

        <div class="column gap-mid settings-column-right">
          <div class="border settings-card column">
            <span class="text-red settings-card-title">{{ $t("settings.section_models") }}</span>
            <div class="separator" />

            <div class="models-grid settings-card-body">
              <div class="field-group">
                <label class="text-bold">{{ $t("models.base_model") }}</label>
                <button
                  type="button"
                  class="button border full-width model-select-button"
                  :disabled="isScanRunning"
                  @click="showBaseModelDialog = true"
                >
                  {{ project_settings.base_model_name || $t("models.select_model") }}
                </button>
                <span
                  v-if="project_settings.base_model_name && !aiModelsManager.isInstalled(project_settings.base_model_name)"
                  class="text-red"
                >
                  {{ $t("models.model_not_available", { name: project_settings.base_model_name }) }}
                </span>
              </div>

              <div class="field-group">
                <label class="text-bold">{{ $t("models.parsing_model") }}</label>
                <button
                  type="button"
                  class="button border full-width model-select-button"
                  :disabled="isScanRunning"
                  @click="showParsingModelDialog = true"
                >
                  {{ project_settings.parsing_model_name || $t("models.select_model") }}
                </button>
                <span
                  v-if="project_settings.parsing_model_name && !aiModelsManager.isInstalled(project_settings.parsing_model_name)"
                  class="text-red"
                >
                  {{ $t("models.model_not_available", { name: project_settings.parsing_model_name }) }}
                </span>
              </div>

              <div class="field-group">
                <label class="text-bold">{{ $t("settings.max_context_window") }}</label>
                <input
                  v-model="maxContextWindowInput"
                  @blur="handleMaxContextWindowBlur"
                  type="number"
                  min="1"
                  inputmode="numeric"
                  :placeholder="$t('settings.max_context_window_placeholder')"
                  class="input-field border full-width"
                  :disabled="isScanRunning"
                />
              </div>

              <div v-if="isMultiAgent" class="field-group">
                <label class="text-bold">{{ $t("settings.max_concurrent_agents") }}</label>
                <input
                  v-model.number="project_settings.max_concurrent_agents"
                  type="number"
                  min="1"
                  inputmode="numeric"
                  class="input-field border full-width"
                  :disabled="isScanRunning"
                />
                <span v-if="isCappedGlobally" class="text-gray capped-globally-note">
                  {{ $t("settings.capped_globally_note", { cap: globalCap }) }}
                </span>
              </div>

              <template v-if="isMultiAgent">
                <div class="separator models-grid-full-row" />

                <div class="field-group">
                  <label class="text-bold">{{ $t("models.orchestrator_model") }}</label>
                  <div class="row gap-low">
                    <button
                      type="button"
                      class="button border full-width model-select-button"
                      :disabled="isScanRunning"
                      @click="showOrchestratorModelDialog = true"
                    >
                      {{ roleModelButtonLabel(project_settings.orchestrator_model_name) }}
                    </button>
                    <button
                      v-if="project_settings.orchestrator_model_name"
                      type="button"
                      class="button border"
                      :disabled="isScanRunning"
                      :title="$t('models.use_base_model')"
                      @click="project_settings.orchestrator_model_name = ''"
                    >
                      ✕
                    </button>
                  </div>
                  <span
                    v-if="project_settings.orchestrator_model_name && !aiModelsManager.isInstalled(project_settings.orchestrator_model_name)"
                    class="text-red"
                  >
                    {{ $t("models.model_not_available", { name: project_settings.orchestrator_model_name }) }}
                  </span>
                </div>

                <div class="field-group">
                  <label class="text-bold">{{ $t("models.scouting_model") }}</label>
                  <div class="row gap-low">
                    <button
                      type="button"
                      class="button border full-width model-select-button"
                      :disabled="isScanRunning"
                      @click="showScoutingModelDialog = true"
                    >
                      {{ roleModelButtonLabel(project_settings.scouting_model_name) }}
                    </button>
                    <button
                      v-if="project_settings.scouting_model_name"
                      type="button"
                      class="button border"
                      :disabled="isScanRunning"
                      :title="$t('models.use_base_model')"
                      @click="project_settings.scouting_model_name = ''"
                    >
                      ✕
                    </button>
                  </div>
                  <span
                    v-if="project_settings.scouting_model_name && !aiModelsManager.isInstalled(project_settings.scouting_model_name)"
                    class="text-red"
                  >
                    {{ $t("models.model_not_available", { name: project_settings.scouting_model_name }) }}
                  </span>
                </div>

                <div class="field-group">
                  <label class="text-bold">{{ $t("models.pentesting_model") }}</label>
                  <div class="row gap-low">
                    <button
                      type="button"
                      class="button border full-width model-select-button"
                      :disabled="isScanRunning"
                      @click="showPentestingModelDialog = true"
                    >
                      {{ roleModelButtonLabel(project_settings.pentesting_model_name) }}
                    </button>
                    <button
                      v-if="project_settings.pentesting_model_name"
                      type="button"
                      class="button border"
                      :disabled="isScanRunning"
                      :title="$t('models.use_base_model')"
                      @click="project_settings.pentesting_model_name = ''"
                    >
                      ✕
                    </button>
                  </div>
                  <span
                    v-if="project_settings.pentesting_model_name && !aiModelsManager.isInstalled(project_settings.pentesting_model_name)"
                    class="text-red"
                  >
                    {{ $t("models.model_not_available", { name: project_settings.pentesting_model_name }) }}
                  </span>
                </div>

                <div class="field-group">
                  <label class="text-bold">{{ $t("models.reporting_model") }}</label>
                  <div class="row gap-low">
                    <button
                      type="button"
                      class="button border full-width model-select-button"
                      :disabled="isScanRunning"
                      @click="showReportingModelDialog = true"
                    >
                      {{ roleModelButtonLabel(project_settings.reporting_model_name) }}
                    </button>
                    <button
                      v-if="project_settings.reporting_model_name"
                      type="button"
                      class="button border"
                      :disabled="isScanRunning"
                      :title="$t('models.use_base_model')"
                      @click="project_settings.reporting_model_name = ''"
                    >
                      ✕
                    </button>
                  </div>
                  <span
                    v-if="project_settings.reporting_model_name && !aiModelsManager.isInstalled(project_settings.reporting_model_name)"
                    class="text-red"
                  >
                    {{ $t("models.model_not_available", { name: project_settings.reporting_model_name }) }}
                  </span>
                </div>

                <div class="field-group">
                  <label class="text-bold">{{ $t("models.foothold_scouting_model") }}</label>
                  <div class="row gap-low">
                    <button
                      type="button"
                      class="button border full-width model-select-button"
                      :disabled="isScanRunning"
                      @click="showFootholdScoutingModelDialog = true"
                    >
                      {{ roleModelButtonLabel(project_settings.foothold_scouting_model_name) }}
                    </button>
                    <button
                      v-if="project_settings.foothold_scouting_model_name"
                      type="button"
                      class="button border"
                      :disabled="isScanRunning"
                      :title="$t('models.use_base_model')"
                      @click="project_settings.foothold_scouting_model_name = ''"
                    >
                      ✕
                    </button>
                  </div>
                  <span
                    v-if="project_settings.foothold_scouting_model_name && !aiModelsManager.isInstalled(project_settings.foothold_scouting_model_name)"
                    class="text-red"
                  >
                    {{ $t("models.model_not_available", { name: project_settings.foothold_scouting_model_name }) }}
                  </span>
                </div>

                <div class="field-group">
                  <label class="text-bold">{{ $t("models.foothold_pentesting_model") }}</label>
                  <div class="row gap-low">
                    <button
                      type="button"
                      class="button border full-width model-select-button"
                      :disabled="isScanRunning"
                      @click="showFootholdPentestingModelDialog = true"
                    >
                      {{ roleModelButtonLabel(project_settings.foothold_pentesting_model_name) }}
                    </button>
                    <button
                      v-if="project_settings.foothold_pentesting_model_name"
                      type="button"
                      class="button border"
                      :disabled="isScanRunning"
                      :title="$t('models.use_base_model')"
                      @click="project_settings.foothold_pentesting_model_name = ''"
                    >
                      ✕
                    </button>
                  </div>
                  <span
                    v-if="project_settings.foothold_pentesting_model_name && !aiModelsManager.isInstalled(project_settings.foothold_pentesting_model_name)"
                    class="text-red"
                  >
                    {{ $t("models.model_not_available", { name: project_settings.foothold_pentesting_model_name }) }}
                  </span>
                </div>

              </template>

              <button
                type="button"
                class="button border full-width models-grid-full-row"
                @click="showPromptDialog = true"
              >
                {{ $t("settings.edit_prompt") }}
              </button>
            </div>
          </div>
        </div>
      </div>

    </div>
  </div>

  <Dialog
    v-if="project_settings !== null"
    v-model:visible="showPromptDialog"
    :title="promptDialogTitle"
  >
    <div class="column gap-low prompt-dialog-body scrollable-panel">
      <div v-if="!isMultiAgent" class="column gap-low">
        <MdEditor
          v-model="project_settings.starting_prompt"
          language="en-US"
          :toolbars-exclude="['github']"
          theme="dark"
        />

        <div class="prompt-legend">
          <span class="text-bold">{{ $t("settings.available_placeholders") }}</span>
          <div class="legend-list">
            <div
              v-for="item in promptPlaceholders"
              :key="item.placeholder"
              class="legend-item"
            >
              <code class="legend-placeholder">{{ item.placeholder }}</code>
              <span class="text-gray">{{ item.description }}</span>
            </div>
          </div>
        </div>
      </div>

      <div v-else class="column gap-low">
        <div class="radio-group full-width prompt-tabs-group">
          <template v-for="tab in promptTabs" :key="tab.id">
            <input
              :id="'prompt-tab-' + tab.id"
              type="radio"
              :value="tab.id"
              v-model="activePromptTab"
              class="radio-input"
            />
            <label :for="'prompt-tab-' + tab.id" class="radio-label">
              {{ tab.label }}
            </label>
          </template>
        </div>

        <MdEditor
          v-model="activePromptText"
          language="en-US"
          :toolbars-exclude="['github']"
          theme="dark"
        />

        <div class="prompt-legend">
          <span class="text-bold">{{ $t("settings.available_placeholders") }}</span>
          <div class="legend-list">
            <div
              v-for="item in activePromptPlaceholders"
              :key="item.placeholder"
              class="legend-item"
            >
              <code class="legend-placeholder">{{ item.placeholder }}</code>
              <span class="text-gray">{{ item.description }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Dialog>

  <Dialog
    v-model:visible="showDeleteDialog"
    :title="$t('project.delete')"
    :no-close-button="true"
  >
    <span class="text-center flex-center" style="margin-bottom: 20px"
      >{{ $t("project.delete_confirm") }}</span
    >
    <div class="row flex-center gap-high" style="padding-inline: 10px">
      <button
        class="button border"
        style="flex-grow: 1"
        @click="confirmDeleteProject"
      >
        <span>{{ $t("universal.yes") }}</span>
      </button>
      <button
        class="button border"
        style="flex-grow: 1"
        @click="showDeleteDialog = false"
      >
        <span>{{ $t("universal.no") }}</span>
      </button>
    </div>
  </Dialog>

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showBaseModelDialog"
    :title="$t('models.select_base_model')"
    :selected-model-name="project_settings.base_model_name"
    @select="onBaseModelSelected"
  />

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showParsingModelDialog"
    :title="$t('models.select_parsing_model')"
    :selected-model-name="project_settings.parsing_model_name"
    @select="onParsingModelSelected"
  />

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showOrchestratorModelDialog"
    :title="$t('models.select_orchestrator_model')"
    :selected-model-name="project_settings.orchestrator_model_name"
    @select="onOrchestratorModelSelected"
  />

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showScoutingModelDialog"
    :title="$t('models.select_scouting_model')"
    :selected-model-name="project_settings.scouting_model_name"
    @select="onScoutingModelSelected"
  />

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showPentestingModelDialog"
    :title="$t('models.select_pentesting_model')"
    :selected-model-name="project_settings.pentesting_model_name"
    @select="onPentestingModelSelected"
  />

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showReportingModelDialog"
    :title="$t('models.select_reporting_model')"
    :selected-model-name="project_settings.reporting_model_name"
    @select="onReportingModelSelected"
  />

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showFootholdScoutingModelDialog"
    :title="$t('models.select_foothold_scouting_model')"
    :selected-model-name="project_settings.foothold_scouting_model_name"
    @select="onFootholdScoutingModelSelected"
  />

  <ModelPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showFootholdPentestingModelDialog"
    :title="$t('models.select_foothold_pentesting_model')"
    :selected-model-name="project_settings.foothold_pentesting_model_name"
    @select="onFootholdPentestingModelSelected"
  />

  <ToolsPickerDialog
    v-if="project_settings !== null"
    v-model:visible="showToolsDialog"
    v-model:enabled-tools="project_settings.enabled_tools"
  />

  <ScopeAuthorizationDialog
    v-if="project_settings !== null"
    v-model:visible="showScopeDialog"
    :project-id="store.openedProject"
    @acknowledgment-status-change="scopeAcknowledged = $event"
  />
</template>

<script setup lang="ts">
import { getProjectSettings, updateProjectSettings } from "@/api";
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { type OllamaModelData, type ProjectSettings } from "@/api/types.gen";
import { useMomosStore } from "@/store/momos_store";
import { aiModelsManager } from "@/components/tools";
import { useI18n } from "vue-i18n";
import { toast } from "vue3-toastify";
import "@/assets/md-editor.css";

import { MdEditor } from "md-editor-v3";
import Dialog from "@/components/reusable/Dialog.vue";
import Tooltip from "@/components/reusable/Tooltip.vue";
import ModelPickerDialog from "./ModelPickerDialog.vue";
import ToolsPickerDialog from "./ToolsPickerDialog.vue";
import ScopeAuthorizationDialog from "./ScopeAuthorizationDialog.vue";

const store = useMomosStore();
const { t } = useI18n();
const project_settings = ref<ProjectSettings | null>(null);
const saveStatus = ref<"saved" | "saving" | "error">("saved");
const isDeleting = ref(false);
const showDeleteDialog = ref(false);
const showBaseModelDialog = ref(false);
const showParsingModelDialog = ref(false);
const showOrchestratorModelDialog = ref(false);
const showScoutingModelDialog = ref(false);
const showPentestingModelDialog = ref(false);
const showReportingModelDialog = ref(false);
const showFootholdScoutingModelDialog = ref(false);
const showFootholdPentestingModelDialog = ref(false);
const showToolsDialog = ref(false);
const showPromptDialog = ref(false);
const showScopeDialog = ref(false);
const maxContextWindowInput = ref<string>("");
// null means "not loaded yet" (renders the loading state), distinct from
// a resolved false ("needs re-acknowledgment") - see the badge in the
// template above.
const scopeAcknowledged = ref<boolean | null>(null);

// Mirrors TargetSettingsDialog.vue's durationInput/handleDurationBlur idea
// for a nullable numeric field - a plain v-model.number on max_context_window
// directly can't distinguish "cleared" from "0", so it's tracked as its own
// string ref and reconciled on blur instead. project_settings itself
// reloads in place (this page isn't remounted per project - see
// load_settings/the openedProject watcher below), so this needs its own
// watcher to re-sync whenever a different project's settings load in.
watch(
  () => project_settings.value?.max_context_window,
  (value) => {
    maxContextWindowInput.value = value != null ? String(value) : "";
  },
  { immediate: true },
);

function handleMaxContextWindowBlur() {
  if (project_settings.value === null) return;

  const trimmed = maxContextWindowInput.value.trim();
  if (!trimmed) {
    project_settings.value.max_context_window = null;
    return;
  }

  const parsed = Number(trimmed);
  if (Number.isFinite(parsed) && parsed > 0) {
    project_settings.value.max_context_window = Math.floor(parsed);
  }

  // Re-format the field from the canonical value - clears out anything
  // that didn't parse (e.g. a negative number/garbage) back to whatever
  // was last actually saved to project_settings.
  maxContextWindowInput.value =
    project_settings.value.max_context_window != null
      ? String(project_settings.value.max_context_window)
      : "";
}

const isScanRunning = computed(
  () => store.getRunningTarget(store.openedProject) !== null,
);

const AUTOSAVE_DEBOUNCE_MS = 800;
// Keyed by project id, not a single shared timer - this component is reused
// across project switches without unmounting (MainPage.vue only unmounts it
// on a tool switch), so a single shared timer would let editing project B
// cancel a still-pending save for project A instead of debouncing its own.
const pendingAutosaves = new Map<
  string,
  { timer: ReturnType<typeof setTimeout>; settings: ProjectSettings }
>();
// Set right before load_settings() assigns a freshly-fetched object into
// project_settings - without this, the deep watch below would see that
// assignment as "the user changed something" and immediately queue a
// redundant save of the exact same data that was just loaded.
let suppressNextAutosave = false;

watch(
  project_settings,
  () => {
    if (suppressNextAutosave) {
      suppressNextAutosave = false;
      return;
    }
    if (project_settings.value === null) return;

    // Captured now, not read inside the timeout - if the user switches
    // projects while this is still pending (store.openedProject changes,
    // project_settings gets reloaded into a new object for it),
    // the closure below must still keep targeting THIS project/object,
    // not whatever becomes current by the time the timer actually fires.
    const projectID = store.openedProject;
    const settingsSnapshot = project_settings.value;

    const existing = pendingAutosaves.get(projectID);
    if (existing) clearTimeout(existing.timer);

    const timer = setTimeout(() => {
      pendingAutosaves.delete(projectID);
      saveSettings(projectID, settingsSnapshot);
    }, AUTOSAVE_DEBOUNCE_MS);
    pendingAutosaves.set(projectID, { timer, settings: settingsSnapshot });
  },
  { deep: true },
);

// Switching tools unmounts this component outright (unlike a project
// switch, which reuses it) - flush every still-pending debounced save
// immediately instead of losing it when its timer never gets to fire.
onUnmounted(() => {
  for (const [projectID, { timer, settings }] of pendingAutosaves) {
    clearTimeout(timer);
    saveSettings(projectID, settings);
  }
  pendingAutosaves.clear();
});

const saveStatusText = computed(() => {
  switch (saveStatus.value) {
    case "saving":
      return t("settings.autosave_saving");
    case "error":
      return t("settings.autosave_error");
    default:
      return t("settings.autosave_saved");
  }
});

const saveStatusClass = computed(() =>
  saveStatus.value === "error" ? "text-red" : "text-gray",
);

const isMultiAgent = computed(
  () => project_settings.value?.pipeline_mode === "multi_agent",
);

const globalCap = computed(() => store.user_settings?.global_max_concurrent_agents ?? null);
const isCappedGlobally = computed(
  () =>
    globalCap.value !== null &&
    project_settings.value?.max_concurrent_agents != null &&
    project_settings.value.max_concurrent_agents > globalCap.value,
);

const promptDialogTitle = computed(() =>
  isMultiAgent.value ? t("settings.pipeline_prompts_title") : t("settings.starting_prompt"),
);

// A role's own model field is empty by design when it should fall back to
// base_model_name at run time (see agent_tools.build_*_agent_tools on the
// backend) - the button says so explicitly rather than looking the same
// as an unset base model.
function roleModelButtonLabel(roleModelName: string | null | undefined): string {
  if (roleModelName) return roleModelName;
  const base = project_settings.value?.base_model_name;
  return base ? t("models.using_base_model", { model: base }) : t("models.select_model");
}

type PromptTabId =
  | "orchestrator"
  | "scouting"
  | "pentesting"
  | "reporting"
  | "foothold_scouting"
  | "foothold_pentesting";
const activePromptTab = ref<PromptTabId>("orchestrator");
const promptTabs: { id: PromptTabId; label: string }[] = [
  { id: "orchestrator", label: t("settings.orchestrator_prompt_tab") },
  { id: "scouting", label: t("settings.scouting_prompt_tab") },
  { id: "pentesting", label: t("settings.pentesting_prompt_tab") },
  { id: "reporting", label: t("settings.reporting_prompt_tab") },
  { id: "foothold_scouting", label: t("settings.foothold_scouting_prompt_tab") },
  { id: "foothold_pentesting", label: t("settings.foothold_pentesting_prompt_tab") },
];

// One MdEditor instance shared across all 4 role prompts (rather than 4
// mounted editors, 3 of them always hidden) - this computed proxies
// through to whichever field activePromptTab currently points at.
const activePromptText = computed<string>({
  get() {
    if (project_settings.value === null) return "";
    switch (activePromptTab.value) {
      case "orchestrator":
        return project_settings.value.orchestrator_starting_prompt ?? "";
      case "scouting":
        return project_settings.value.scouting_starting_prompt ?? "";
      case "pentesting":
        return project_settings.value.pentesting_starting_prompt ?? "";
      case "reporting":
        return project_settings.value.reporting_starting_prompt ?? "";
      case "foothold_scouting":
        return project_settings.value.foothold_scouting_starting_prompt ?? "";
      case "foothold_pentesting":
        return project_settings.value.foothold_pentesting_starting_prompt ?? "";
    }
  },
  set(value) {
    if (project_settings.value === null) return;
    switch (activePromptTab.value) {
      case "orchestrator":
        project_settings.value.orchestrator_starting_prompt = value;
        break;
      case "scouting":
        project_settings.value.scouting_starting_prompt = value;
        break;
      case "pentesting":
        project_settings.value.pentesting_starting_prompt = value;
        break;
      case "reporting":
        project_settings.value.reporting_starting_prompt = value;
        break;
      case "foothold_scouting":
        project_settings.value.foothold_scouting_starting_prompt = value;
        break;
      case "foothold_pentesting":
        project_settings.value.foothold_pentesting_starting_prompt = value;
        break;
    }
  },
});

const promptPlaceholders = [
  { placeholder: "{{name}}", description: t("project.placeholder_name") },
  { placeholder: "{{description}}", description: t("project.placeholder_description") },
  { placeholder: "{{ipv4}}", description: t("project.placeholder_ipv4") },
  { placeholder: "{{ipv6}}", description: t("project.placeholder_ipv6") },
  { placeholder: "{{ports}}", description: t("project.placeholder_ports") },
];

// The two foothold prompts are Foothold-scoped, not Target-scoped - a
// completely different placeholder set from promptPlaceholders above, filled
// in by the backend's render_foothold_prompt (common.py) rather than
// render_target_prompt.
const footholdPromptPlaceholders = [
  { placeholder: "{{host}}", description: t("project.placeholder_foothold_host") },
  { placeholder: "{{protocol}}", description: t("project.placeholder_foothold_protocol") },
  { placeholder: "{{username}}", description: t("project.placeholder_foothold_username") },
];

// pentesting_starting_prompt is the only Target-scoped role template that
// also supports {{attack_vector}} (the assigned vector's description) - see
// pentesting_starting_prompt in the backend's project_scheme.py.
// foothold_pentesting_starting_prompt has the same role's own equivalent,
// {{foothold_attack_vector}}, on top of the foothold placeholders above.
const activePromptPlaceholders = computed(() => {
  if (activePromptTab.value === "pentesting") {
    return [
      ...promptPlaceholders,
      { placeholder: "{{attack_vector}}", description: t("project.placeholder_attack_vector") },
    ];
  }
  if (activePromptTab.value === "foothold_pentesting") {
    return [
      ...footholdPromptPlaceholders,
      {
        placeholder: "{{foothold_attack_vector}}",
        description: t("project.placeholder_foothold_attack_vector"),
      },
    ];
  }
  if (activePromptTab.value === "foothold_scouting") {
    return footholdPromptPlaceholders;
  }
  return promptPlaceholders;
});

async function load_settings(projectID: string) {
  if (projectID.length === 0) {
    project_settings.value = null;
    return;
  }

  const result = await getProjectSettings({
    path: { project_id: projectID },
  });

  // A slower fetch for a project the user has since navigated away from
  // must not clobber whatever the now-current project's own fetch already
  // loaded (or is still loading) - this page is reused across project
  // switches without unmounting, so project_settings is shared state.
  if (store.openedProject !== projectID) return;

  if (result.error) {
    console.error("Failed to fetch settings:", result.error);
    project_settings.value = null;
    return;
  }

  suppressNextAutosave = true;
  project_settings.value = result.data;
  if (result.data) store.setProjectSettings(projectID, result.data);
}

// A separate fetch from load_settings - the badge is about the project's
// *scope* authorization, not its ProjectSettings row, and a failure here
// shouldn't block the rest of the settings page from loading.
async function loadAcknowledgmentStatus(projectID: string) {
  if (projectID.length === 0) {
    scopeAcknowledged.value = null;
    return;
  }

  try {
    const isAcknowledged = await store.getAcknowledgmentStatus(projectID);

    // Same stale-response guard as load_settings - a slower fetch for a
    // project the user has since navigated away from must not clobber the
    // now-current project's own status.
    if (store.openedProject !== projectID) return;
    scopeAcknowledged.value = isAcknowledged;
  } catch (error) {
    console.error("Failed to load acknowledgment status:", error);
  }
}

// Autosave only (see the deep watch above) - no manual Save button, so
// this is never called directly from the template. Status is reported
// inline via saveStatus/saveStatusText (teleported into the page title
// row - see the template) rather than a toast, which would fire on every
// debounced autosave and quickly become noise. Takes projectID/settings
// as explicit args rather than reading store.openedProject/project_settings
// itself - see the watcher above for why (a project switch mid-debounce
// must not retarget an already-scheduled save).
async function saveSettings(projectID: string, settings: ProjectSettings) {
  saveStatus.value = "saving";

  try {
    const result = await updateProjectSettings({
      body: settings,
      path: { project_id: projectID },
    });

    if (result.error) {
      console.error("Failed to update settings:", result.error);
      saveStatus.value = "error";
      toast.error(t("settings.autosave_error"));
      return;
    }

    saveStatus.value = "saved";
    store.setProjectSettings(projectID, settings);
  } catch (error) {
    console.error("Failed to update settings:", error);
    saveStatus.value = "error";
    // The saveStatus text is teleported into this page's own header, so a
    // failure here is otherwise invisible once the user has navigated away
    // (saveSettings can still be reached from a flushed autosave above) -
    // toast is global and survives this component unmounting.
    toast.error(t("settings.autosave_error"));
  }
}

function onBaseModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.base_model_name = model.name;
  }
}

function onParsingModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.parsing_model_name = model.name;
  }
}

function onOrchestratorModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.orchestrator_model_name = model.name;
  }
}

function onScoutingModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.scouting_model_name = model.name;
  }
}

function onPentestingModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.pentesting_model_name = model.name;
  }
}

function onReportingModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.reporting_model_name = model.name;
  }
}

function onFootholdScoutingModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.foothold_scouting_model_name = model.name;
  }
}

function onFootholdPentestingModelSelected(model: OllamaModelData) {
  if (project_settings.value !== null) {
    project_settings.value.foothold_pentesting_model_name = model.name;
  }
}

// Mirrors the backend's own rule (project_router.py's update_project_settings):
// allow_install_packages only makes sense with allow_shell also on - there'd
// be nothing to do with a newly installed package without shell access to
// it. Uncheck it here too so a save never fails on the resulting 400.
function onAllowShellChanged() {
  if (project_settings.value !== null && !project_settings.value.allow_shell) {
    project_settings.value.allow_install_packages = false;
  }
}

async function confirmDeleteProject() {
  isDeleting.value = true;

  try {
    await store.deleteProject(store.openedProject);
    showDeleteDialog.value = false;
    toast.success(t("notify.project_deleted"));
    await load_settings(store.openedProject);
  } catch (error) {
    console.error("Failed to delete project:", error);
    toast.error(t("notify.project_delete_failed"));
  } finally {
    isDeleting.value = false;
  }
}

onMounted(async () => {
  // aiModelsManager.installed_models (read by the six model-mismatch
  // warnings below) starts empty and is otherwise only populated as a side
  // effect of AISettings.vue/ProjectDialog.vue mounting first - a user who
  // navigates straight here would see every configured model incorrectly
  // flagged "not installed" until something else happened to populate it.
  // Not awaited: it's unrelated to project_settings, so it must not delay
  // this page's own gating fetch below. installed_models is connection-
  // scoped, not project-scoped (ConnectionSettings.vue already refreshes it
  // itself on a connection change), so this only needs to run once here,
  // not again in the openedProject watcher further down.
  aiModelsManager
    .initialize()
    .catch((error) => console.error("Failed to load installed models:", error));

  await load_settings(store.openedProject);
  store.loadRunningTarget(store.openedProject);
  loadAcknowledgmentStatus(store.openedProject);

  // user_settings is normally already populated by main.ts's boot-time
  // loadUserSettings call (see applyPersistedAccentColor) - this only
  // covers a slow/failed boot fetch, or this component mounting before
  // boot finishes, so the globally-capped note stays reliably correct
  // rather than depending on that load order elsewhere.
  if (store.user_settings === null) {
    store.loadUserSettings().catch((error) => console.error("Failed to load user settings:", error));
  }
});

watch(
  () => store.openedProject,
  async (projectID) => {
    await load_settings(projectID);
    store.loadRunningTarget(projectID);
    loadAcknowledgmentStatus(projectID);
  },
);
</script>

<style scoped>
.settings-wrapper {
  width: 98.5%;
  height: 82vh;
  padding: 1rem;
  box-sizing: border-box;
  overflow-y: auto;
}

.settings-left {
  max-width: 1100px;
}

/* The prompt editor moved into an on-demand Dialog (see showPromptDialog) -
   not used often enough to justify permanently reserving a whole second
   column for it, so the cards below get to use the freed width instead.
   Pipeline+Behavior stack into one narrower column; Models (the card with
   the most fields, especially in Multi Agent mode) gets its own wider one
   and lays its fields out two-per-row (.models-grid below) - both of
   which keep it from towering over its neighbor instead of just
   stretching something to paper over the difference. */
.settings-cards-row {
  flex-wrap: wrap;
  align-items: flex-start;
}

.settings-column-left {
  flex: 1 1 320px;
}

.settings-column-right {
  flex: 1 1 560px;
}

.field-group {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

/* Groups related fields into a titled panel - same card chrome
   Overview's own cards use (.border + a .text-red title + .separator),
   reused here instead of inventing a new "settings section" look. */
.settings-card {
  width: 100%;
  padding-bottom: var(--spacing-md);
}

.settings-card-title {
  padding: var(--spacing-sm) var(--spacing-md) 0;
}

.settings-card-body {
  padding: var(--spacing-md) var(--spacing-md) 0;
}

/* Models has by far the most fields (especially in Multi Agent mode) -
   two per row instead of one keeps it growing sideways into the wider
   .settings-column-right rather than stacking tall, matching
   Pipeline+Behavior's combined height on the left instead of dwarfing
   it. */
.models-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--spacing-md) var(--spacing-lg);
  padding: var(--spacing-md) var(--spacing-md) 0;
}

.models-grid-full-row {
  grid-column: 1 / -1;
}


/* Same sizing ModelPickerDialog.vue's own .model-picker-body uses for its
   big dialog body. */
.prompt-dialog-body {
  width: 85vw;
  max-height: 80vh;
}

.delete-button {
  padding: 0.6rem 1.2rem;
  min-width: 180px;
}

.delete-button:disabled {
  opacity: 0.7;
  cursor: not-allowed;
}

.model-select-button {
  justify-content: flex-start;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  /* A bare <button> gets the browser's own UA padding instead of
     .input-field's explicit --spacing-sm/--spacing-md - without this,
     every button in .settings-left renders shorter than the inputs next
     to it. */
  padding: var(--spacing-sm) var(--spacing-md);
}

/* Chrome/Safari/Edge's number-input step arrows - not useful for a value
   like context window nobody increments one at a time, and removing them
   avoids the extra width they'd otherwise reserve next to max-context's
   input-field. */
.settings-left input[type="number"]::-webkit-outer-spin-button,
.settings-left input[type="number"]::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}

.settings-left input[type="number"] {
  -moz-appearance: textfield;
}

/* Same technique VulnerabilityEditDialog.vue's .severity-group already
   uses to stretch a .radio-group's pills evenly across its container,
   instead of leaving them sized to content with empty space after. */
.prompt-tabs-group .radio-label {
  flex: 1;
}

.prompt-legend {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}

.legend-list {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 1.2rem;
}

.legend-item {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.85rem;
}

.legend-placeholder {
  padding: 2px 6px;
  border: 1px solid var(--border-primary);
  border-radius: 4px;
  font-size: 0.8rem;
  white-space: nowrap;
}

/* Teleported into ContextView's title row (#context-header-extra) - see
   the Teleport at the top of this template. Rendered here, not there,
   since this component owns the autosave state it reflects. */
.save-status-text {
  font-family: var(--font-mono);
  font-size: 0.85rem;
  white-space: nowrap;
}
</style>
