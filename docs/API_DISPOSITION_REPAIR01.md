# API_DISPOSITION_REPAIR01

> 审计报告 51 个「全前端无调用」的 api 方法处置。本轮已接线 1 个（qualityAlerts），下表为剩余 **50** 个。
> 判定方式：路径重复检测 + 是否已有替代接口 + 是否属业务主线；**未逐项调用验证的不声称已处理**。

| # | api 方法 | 路径 | 处置 |
|---|---|---|---|
| 1 | `addSelectionRequirement` | `/api/selection-versions/${versionId}/requirements` | 保留（内部/后续） |
| 2 | `applyAnalysis` | `/api/projects/${projectId}/tasks/batch` | 废弃候选（重复定义） |
| 3 | `batchTasks` | `/api/projects/${projectId}/tasks/batch` | 废弃候选（重复定义） |
| 4 | `bindQuoteAnalysis` | `/api/pricing/quote-versions/${versionId}/bind-analysis` | 保留（内部/后续） |
| 5 | `confirmAnalysisVersion` | `/api/analysis-versions/${versionId}/confirm` | 补接候选（业务主线） |
| 6 | `createAnalysisVersion` | `/api/tenders/${tenderId}/analysis/versions` | 补接候选（业务主线） |
| 7 | `createQuoteVersion` | `/api/pricing/tenders/${tenderId}/quote-versions` | 保留（内部/后续） |
| 8 | `editAnalysisItem` | `/api/analysis-items/${itemId}` | 补接候选（业务主线） |
| 9 | `ensureQuote` | `/api/pricing/tenders/${tenderId}/quote` | 保留（内部/后续） |
| 10 | `getApprovedVersion` | `/api/strategies/${id}/approved-version?tenant_id=${tenantId}` | 保留（内部/后续） |
| 11 | `getAuthoritativeVersion` | `/api/selections/${selectionId}/confirmed?tenant_id=${tenantId}` | 保留（内部/后续） |
| 12 | `getBidProject` | `/api/projects/${id}` | 保留（详情接口，UI 需按需接入） |
| 13 | `getDocHistory` | `/api/agents/${encodeURIComponent(agentId)}/tools` | 保留（内部/后续） |
| 14 | `getEnterprise` | `/api/enterprises/${id}` | 保留（详情接口，UI 需按需接入） |
| 15 | `getExecutionTimeline` | `/api/ai/audit/${executionId}/timeline?tenant_id=${tenantId}` | 保留（内部/后续） |
| 16 | `getFallbackHistory` | `/api/ai/audit/history/fallbacks?tenant_id=${tenantId}&limit=${limit}` | 保留（内部/后续） |
| 17 | `getHumanApprovalHistory` | `/api/ai/audit/history/human-approvals?tenant_id=${tenantId}&limit=${li` | 保留（内部/后续） |
| 18 | `getProviderHistory` | `/api/ai/audit/history/providers?tenant_id=${tenantId}&limit=${limit}` | 保留（内部/后续） |
| 19 | `getResults` | `/api/knowledge/products?q=${encodeURIComponent(q)}` | 保留（内部/后续） |
| 20 | `getScoreCard` | `/api/score-cards/${id}?tenant_id=${tenantId}` | 保留（详情接口，UI 需按需接入） |
| 21 | `getSecurityEvents` | `/api/ai/audit/history/security?tenant_id=${tenantId}&limit=${limit}` | 保留（内部/后续） |
| 22 | `getSelectionSnapshot` | `/api/selected-snapshots/${snapshotId}?tenant_id=${tenantId}` | 保留（内部/后续） |
| 23 | `getSolution` | `/api/solutions/${id}?tenant_id=${tenantId}` | 保留（详情接口，UI 需按需接入） |
| 24 | `getStrategy` | `/api/strategies/${id}?tenant_id=${tenantId}` | 保留（详情接口，UI 需按需接入） |
| 25 | `getTender` | `/api/tenders/${id}` | 保留（详情接口，UI 需按需接入） |
| 26 | `getTrace` | `/api/traces/${traceId}?tenant_id=${tenantId}` | 保留（内部/后续） |
| 27 | `inqUpdateLetter` | `/api/inquiry-letters/${id}` | 补接候选（业务主线） |
| 28 | `linkAnalysisScore` | `/api/analysis-items/${itemId}/score-links` | 补接候选（业务主线） |
| 29 | `linkAnalysisStrategy` | `/api/analysis-items/${itemId}/strategy-links` | 补接候选（业务主线） |
| 30 | `linkQuoteItemSnapshot` | `/api/quote-items/${quoteItemId}/link-snapshot` | 保留（内部/后续） |
| 31 | `listAuditEvents` | `/api/ai/audit/events?tenant_id=${tenantId}${qs ? ` | 保留（内部/后续） |
| 32 | `listSolutionVersions` | `/api/solutions/${id}/versions?tenant_id=${tenantId}` | 补接候选（业务主线） |
| 33 | `matchAiAssist` | `/api/matches/ai-assist` | 保留（内部/后续） |
| 34 | `msCreateMilestone` | `/api/milestones/${id}` | 补接候选（业务主线） |
| 35 | `pgGetSectionTask` | `/api/proposal-generation/section-tasks/${stId}` | 保留（内部/后续） |
| 36 | `previewQuoteFromAnalysis` | `/api/pricing/tenders/${tenderId}/quote-preview?analysis_version_id=${a` | 保留（内部/后续） |
| 37 | `priceMethods` | `/api/price-eval/projects/${projectId}/quotes` | 保留（内部/后续） |
| 38 | `processJob` | `/api/jobs/${jobId}/process` | 保留（内部/后续） |
| 39 | `projectSolutionDetail` | `/api/projects/${projectId}/solutions/${solutionId}` | 补接候选（业务主线） |
| 40 | `put` | `/api/score-cards/${cardId}/completeness` | 保留（内部/后续） |
| 41 | `qualitySubmitCheck` | `/api/quality/tasks/${taskId}/submit-check` | 保留（内部/后续） |
| 42 | `saveCost` | `/api/projects/${projectId}/cost` | 保留（内部/后续） |
| 43 | `sourcingCandidates` | `/api/sourcing/projects/${projectId}/candidates` | 保留（内部/后续） |
| 44 | `submitAnalysisVersion` | `/api/analysis-versions/${versionId}/submit` | 补接候选（业务主线） |
| 45 | `supersedeAnalysisVersion` | `/api/analysis-versions/${versionId}/supersede` | 补接候选（业务主线） |
| 46 | `templateUpload` | `Bearer ${token}` | 保留（内部/后续） |
| 47 | `upsertDeliveryItem` | `/api/delivery/packages/${id}/items` | 保留（内部/后续） |
| 48 | `verifyQuoteSnapshot` | `/api/pricing/quote-versions/${versionId}/snapshot/verify?snapshot_id=$` | 保留（内部/后续） |
| 49 | `verifySelectionSnapshot` | `/api/selected-snapshots/${snapshotId}/verify?tenant_id=${tenantId}` | 保留（内部/后续） |
| 50 | `workbenchTaskVersions` | `/api/workbench/tasks/${taskId}/versions` | 保留（内部/后续） |

## 分类汇总

- 保留（内部/后续）: 31
- 废弃候选（重复定义）: 2
- 补接候选（业务主线）: 11
- 保留（详情接口，UI 需按需接入）: 6

## 本轮实际处理

- `qualityAlerts`：**已接线**（QualityAlerts 页改用该封装，替代手写 fetch + 错误租户头）。
- 其余 50 个：**未处理**，本轮不删不合并，保留原状。
