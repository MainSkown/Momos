<template>
  <div class="column layout-container">
    
    <!-- First row -->
    <!-- Removed full-width because flex layout will handle it cleanly -->
    <div class="row">
      <!-- Targets -->
      <Targets class="field" />      

      <!-- Attack Vectors -->
      <AttackVectors class="field" />
    </div>

    <!-- Second row -->
    <div class="row">
      <!-- User Console-->
       <UserConsole class="field"/>
      <!-- Agent Logs -->
      <AgentLogs class="field" />
    </div>

  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import Targets from "./Targets.vue";
import UserConsole from "./UserConsole.vue";
import AgentLogs from "./AgentLogs.vue";
import AttackVectors from "./AttackVectors.vue";

const target = ref<string>();
</script>

<style scoped lang="css">
.layout-container {
  height: 82vh;
  
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
}

.row {
  display: flex;
  justify-content: space-evenly;
  flex: 1; 
  min-height: 0;
}

.field {
  flex: 1;
  margin: 5px;
  min-height: 0;
  /* Without this a panel can't shrink below its content's min-width (the
     Attack Vectors board's 5 columns), which shifts the row's 50/50 split
     out of line with the row below. */
  min-width: 0;

  display: flex;
  flex-direction: column;
}
</style>