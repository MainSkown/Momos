<template>
  <Tooltip block align="start" max-width="480px">
    <div class="border vector-card" :class="cardClasses">
      <span
        v-if="vector.linked_vulnerability_id"
        class="material-icons-outlined vector-reported-icon"
        :title="t('attack_vectors.reported')"
        >task_alt</span
      >
      <span class="vector-name">{{ vector.name }}</span>
    </div>

    <template #content>
      <div class="vector-tooltip">
        <div class="text-bold vector-tooltip-name">{{ vector.name }}</div>
        <div v-if="vector.port != null" class="vector-tooltip-field vector-tooltip-field--inline">
          <span class="text-gray">{{ t("attack_vectors.tooltip_port") }}</span>
          <span>{{ vector.port }}</span>
        </div>
        <div class="vector-tooltip-field">
          <span class="text-gray">{{ t("attack_vectors.tooltip_description") }}</span>
          <span class="vector-tooltip-description">{{ vector.description }}</span>
        </div>
      </div>
    </template>
  </Tooltip>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useI18n } from "vue-i18n";
import Tooltip from "@/components/reusable/Tooltip.vue";
import type { ResponseAttackVector, ResponseFootholdAttackVector } from "@/api/types.gen";

const props = defineProps<{
  vector: ResponseAttackVector | ResponseFootholdAttackVector;
  critical?: boolean;
  clickable?: boolean;
}>();

const { t } = useI18n();

const cardClasses = computed(() => ({
  "severity-critical": props.critical,
  "vector-card-clickable": props.clickable,
}));
</script>

<style scoped lang="css">
.vector-card {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: flex-start;
  gap: 4px;
  padding: 6px;
  font-size: 0.8rem;
}

.vector-card-clickable {
  cursor: pointer;
}

.vector-card-clickable:hover {
  background: var(--hover-bg);
}

.vector-reported-icon {
  font-size: 1rem;
  line-height: 1.2;
  flex-shrink: 0;
}

.vector-name {
  overflow-wrap: anywhere;
  min-width: 0;
}

.vector-tooltip {
  display: flex;
  flex-direction: column;
  gap: 6px;
  text-align: left;
}

.vector-tooltip-field {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.vector-tooltip-field--inline {
  flex-direction: row;
  gap: 8px;
}

.vector-tooltip-description {
  white-space: pre-wrap;
}
</style>
