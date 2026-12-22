# Impact finding: results

Split `test`; 4158 sections; 315 events, 230 with labels (the others are not scored); 69 events have a `diff` query different from `full`.

Every number is a mean over events. recall@k: share of an event's labelled sections in the top k. doc_recall@k: share of its labelled documents with a section in the top k. MRR: mean reciprocal rank of the first labelled section. Interval: 95 % bootstrap over events (seed 13).

Graph variants are named `<base>+<edges>/n<seeds>/h<hops>/d<decay>`; the graph is the knowledge base before the upload, reached from the base method's best sections (experiments/impact/graph.py).

- code_commit: `d06902bee9f678e96bccff52c2900ebdcf7924dc`
- dataset_commit: `63ed108d40d3458d868d2329b4244f849eaae5ad`
- config: `config/exp_impact.yaml`
- config_sha256: `58fa6551fcdd8c8222b7c41fa0dab2b96f7a8d9db742f376a48bae57ed0fdfa2`
- seed: `13`
- embedding_model: `Qwen/Qwen3-Embedding-8B@1d8ad4ca9b3dd8059ad90a75d4983776a23d44af`

Method settings:

```json
{
 "embed": {
  "model": "Qwen/Qwen3-Embedding-8B",
  "revision": "1d8ad4ca9b3dd8059ad90a75d4983776a23d44af",
  "dtype": "bfloat16",
  "max_tokens": 4096,
  "query_pieces": 2837,
  "seconds": 3.2,
  "encode_seconds": 0.0,
  "texts": 2637,
  "cached": 2637,
  "embedded": 0
 },
 "graph": {
  "related_criterion": "top_k:5",
  "files": {
   "edges_structural.jsonl": 6441,
   "edges_related.jsonl": 38389,
   "edges_depends_within.jsonl": null,
   "edges_depends_cross.jsonl": null
  },
  "edges": {
   "REFERENCES": 2283,
   "RELATED": 13371,
   "DEPENDS": 0
  },
  "edge_sets_skipped_no_edges": [],
  "seeds": [
   0,
   5
  ],
  "hops": [
   2
  ],
  "decay": [
   0.7,
   0.9
  ],
  "normalisation": "min-max over candidates",
  "dest_weight": [
   1.0
  ],
  "combine": [
   "sum"
  ]
 }
}
```

## All scorable events

| method / query | events | recall@10 (95%) | recall@5 (95%) | recall@20 (95%) | recall@50 (95%) | MRR (95%) | doc_recall@10 | precision@10 |
|---|---|---|---|---|---|---|---|---|
| bm25/full | 230 | 0.547 (0.501–0.592) | 0.417 (0.374–0.465) | 0.674 (0.632–0.718) | 0.779 (0.738–0.818) | 0.484 (0.436–0.536) | 0.812 | 0.134 |
| bm25/diff | 230 | 0.685 (0.640–0.729) | 0.533 (0.486–0.579) | 0.789 (0.750–0.826) | 0.869 (0.835–0.899) | 0.603 (0.551–0.652) | 0.881 | 0.157 |
| embed/full | 230 | 0.497 (0.450–0.546) | 0.378 (0.330–0.424) | 0.650 (0.603–0.697) | 0.793 (0.749–0.833) | 0.449 (0.399–0.498) | 0.801 | 0.120 |
| embed/diff | 230 | 0.625 (0.579–0.669) | 0.504 (0.456–0.550) | 0.753 (0.712–0.792) | 0.872 (0.841–0.900) | 0.566 (0.515–0.613) | 0.877 | 0.140 |
| rrf/full | 230 | 0.649 (0.604–0.695) | 0.509 (0.464–0.556) | 0.785 (0.744–0.824) | 0.894 (0.862–0.925) | 0.549 (0.498–0.600) | 0.888 | 0.158 |
| rrf/diff | 230 | 0.751 (0.710–0.791) | 0.619 (0.575–0.662) | 0.859 (0.826–0.892) | 0.947 (0.925–0.967) | 0.662 (0.614–0.709) | 0.924 | 0.175 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 230 | 0.648 (0.603–0.693) | 0.513 (0.468–0.560) | 0.770 (0.727–0.810) | 0.879 (0.847–0.911) | 0.549 (0.498–0.600) | 0.881 | 0.158 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 230 | 0.730 (0.689–0.771) | 0.600 (0.556–0.643) | 0.828 (0.790–0.863) | 0.915 (0.886–0.941) | 0.663 (0.615–0.711) | 0.910 | 0.170 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 230 | 0.584 (0.537–0.629) | 0.438 (0.392–0.487) | 0.741 (0.701–0.783) | 0.841 (0.803–0.877) | 0.450 (0.404–0.500) | 0.863 | 0.142 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 230 | 0.699 (0.655–0.743) | 0.556 (0.509–0.606) | 0.819 (0.782–0.855) | 0.893 (0.862–0.922) | 0.567 (0.517–0.620) | 0.908 | 0.160 |

## Paired against the strongest baseline without a graph

Baseline: the best recall@10 among the methods without a graph, on this split and query. Difference: method minus baseline, mean over the same events, 95 % bootstrap interval. p: two-sided sign-flip test, 10000 flips, not corrected for the number of comparisons.

| method / query | baseline | recall@10 difference (95%), p, better / worse | recall@50 difference (95%), p, better / worse | reciprocal_rank difference (95%), p, better / worse |
|---|---|---|---|---|
| bm25/full | rrf | -0.102 (-0.144..-0.062), p=0.0001, 25 / 70 | -0.115 (-0.151..-0.082), p=0.0001, 6 / 57 | -0.065 (-0.108..-0.022), p=0.0032, 51 / 111 |
| bm25/diff | rrf | -0.067 (-0.108..-0.029), p=0.0011, 26 / 61 | -0.078 (-0.106..-0.051), p=0.0001, 4 / 45 | -0.060 (-0.102..-0.020), p=0.0058, 39 / 95 |
| embed/full | rrf | -0.152 (-0.201..-0.102), p=0.0001, 25 / 88 | -0.102 (-0.139..-0.066), p=0.0001, 9 / 54 | -0.100 (-0.149..-0.052), p=0.0001, 45 / 120 |
| embed/diff | rrf | -0.127 (-0.169..-0.086), p=0.0001, 20 / 79 | -0.075 (-0.105..-0.047), p=0.0001, 7 / 47 | -0.097 (-0.142..-0.048), p=0.0002, 35 / 109 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | rrf | -0.001 (-0.006..+0.003), p=1.0000, 1 / 1 | -0.015 (-0.035..+0.002), p=0.1100, 2 / 8 | -0.000 (-0.001..+0.001), p=0.8438, 13 / 10 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | rrf | -0.022 (-0.046..+0.001), p=0.0787, 3 / 12 | -0.032 (-0.052..-0.014), p=0.0017, 0 / 11 | +0.000 (-0.020..+0.021), p=0.9751, 10 / 13 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | rrf | -0.065 (-0.101..-0.032), p=0.0004, 22 / 46 | -0.054 (-0.085..-0.025), p=0.0004, 10 / 38 | -0.099 (-0.142..-0.054), p=0.0001, 53 / 107 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | rrf | -0.053 (-0.088..-0.018), p=0.0029, 23 / 45 | -0.054 (-0.079..-0.031), p=0.0001, 7 / 34 | -0.095 (-0.139..-0.051), p=0.0003, 36 / 95 |

## Human-checked labels only

| method / query | events | recall@10 (95%) | recall@5 (95%) | recall@20 (95%) | recall@50 (95%) | MRR (95%) | doc_recall@10 | precision@10 |
|---|---|---|---|---|---|---|---|---|
| bm25/full | 30 | 0.620 (0.498–0.737) | 0.438 (0.313–0.563) | 0.738 (0.617–0.849) | 0.771 (0.650–0.872) | 0.472 (0.344–0.611) | 0.827 | 0.130 |
| bm25/diff | 30 | 0.770 (0.661–0.872) | 0.627 (0.494–0.754) | 0.854 (0.761–0.933) | 0.866 (0.771–0.944) | 0.644 (0.515–0.770) | 0.927 | 0.153 |
| embed/full | 30 | 0.484 (0.353–0.625) | 0.344 (0.218–0.484) | 0.653 (0.522–0.781) | 0.883 (0.794–0.956) | 0.385 (0.256–0.531) | 0.848 | 0.103 |
| embed/diff | 30 | 0.673 (0.559–0.786) | 0.583 (0.441–0.719) | 0.764 (0.661–0.861) | 0.950 (0.900–0.989) | 0.599 (0.455–0.736) | 0.948 | 0.133 |
| rrf/full | 30 | 0.682 (0.558–0.806) | 0.577 (0.443–0.700) | 0.810 (0.711–0.899) | 0.903 (0.825–0.967) | 0.585 (0.456–0.713) | 0.888 | 0.140 |
| rrf/diff | 30 | 0.810 (0.711–0.899) | 0.693 (0.570–0.810) | 0.860 (0.769–0.938) | 0.931 (0.856–0.989) | 0.753 (0.629–0.867) | 0.938 | 0.163 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 30 | 0.682 (0.558–0.806) | 0.577 (0.443–0.700) | 0.799 (0.698–0.893) | 0.892 (0.811–0.967) | 0.585 (0.457–0.713) | 0.877 | 0.140 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 30 | 0.810 (0.711–0.899) | 0.704 (0.582–0.826) | 0.860 (0.769–0.938) | 0.919 (0.844–0.983) | 0.769 (0.646–0.881) | 0.938 | 0.163 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 30 | 0.643 (0.519–0.766) | 0.511 (0.377–0.641) | 0.788 (0.683–0.878) | 0.843 (0.749–0.926) | 0.485 (0.356–0.621) | 0.899 | 0.137 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 30 | 0.777 (0.660–0.876) | 0.644 (0.505–0.779) | 0.821 (0.727–0.906) | 0.877 (0.788–0.950) | 0.647 (0.515–0.777) | 0.932 | 0.157 |

## recall@10 by event type (source | upload_as | classification)

| method / query | synthetic|existing_knowledge_update|superseding | synthetic|new_knowledge|conflicting | synthetic|new_knowledge|superseding |
|---|---|---|---|
| (events) | 69 | 73 | 88 |
| bm25/full | 0.453 | 0.618 | 0.562 |
| bm25/diff | 0.913 | 0.618 | 0.562 |
| embed/full | 0.311 | 0.514 | 0.630 |
| embed/diff | 0.735 | 0.514 | 0.630 |
| rrf/full | 0.535 | 0.715 | 0.684 |
| rrf/diff | 0.876 | 0.715 | 0.684 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 0.531 | 0.715 | 0.684 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 0.803 | 0.715 | 0.684 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 0.482 | 0.658 | 0.602 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 0.865 | 0.658 | 0.602 |

## Events missed most (diff query)

### bm25 / diff

- **syn-65dac7ef9f785675-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 3]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 472), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 736)
  - top 3: `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#how-to-update-objects`, `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#default-field-values`
- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.003, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 324)
  - top 3: `content/en/docs/contribute/style/hugo-shortcodes/index.md#glossary/glossary-demo`, `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-binding-creation-or-update`, `content/en/docs/reference/access-authn-authz/rbac.md#serviceaccount-permissions`
- **syn-d8b4b80b5b96e32e-conflicting** (new_knowledge, conflicting, human-verified): recall@10 0.000, RR 0.003, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready and reachable]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 796), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 314), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 352), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1880)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/service.md#virtual-ips-and-service-proxies/iptables-proxy-mode`, `content/en/docs/tasks/debug-application-cluster/debug-service.md#setup`
- **syn-da314cf22ab11f03-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.004, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> `apiVersion`, `kind`, `metadata`, and `metadata.namespace` (an explicit namespace is required)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 450), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 270), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 858), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 864), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 744), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 1502), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 912), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 526)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures/pod-backoff-failure-policy`, `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec/parallel-execution-for-jobs`
- **syn-65dac7ef9f785675-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.005, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 2]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 352), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 207)
  - top 3: `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/concepts/workloads/controllers/replicaset.md#example`, `content/en/docs/concepts/workloads/controllers/deployment.md#writing-a-deployment-spec/selector`
- **syn-d8b4b80b5b96e32e-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.011, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready, serving, and draining]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 306), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 95), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 96), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1221)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/serving`, `content/en/docs/concepts/workloads/pods/pod-lifecycle.md#termination-of-pods`
- **syn-81ba486a4bdb90b6-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.015, 2 labelled sections
  - fact: Service Catalog installation requires kubectl/Kubernetes v1.7 or higher. [v1.7 -> v1.16]
  - missed in top 10: `content/en/docs/tasks/service-catalog/install-service-catalog-using-helm.md#before-you-begin` (rank 67), `content/en/docs/tasks/service-catalog/install-service-catalog-using-sc.md#before-you-begin` (rank 294)
  - top 3: `content/en/docs/concepts/extend-kubernetes/service-catalog.md#architecture/api-resources`, `content/en/docs/concepts/extend-kubernetes/service-catalog.md#usage/binding-to-a-managed-service`, `content/en/docs/concepts/extend-kubernetes/service-catalog.md#usage/provisioning-a-new-instance`
- **syn-ae99309b6204d17b-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.022, 5 labelled sections
  - fact: The .spec.template is a pod template. [pod template -> reference to a PodTemplate object]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/pod-template` (rank 113), `content/en/docs/concepts/workloads/controllers/deployment.md#writing-a-deployment-spec/pod-template` (rank 45), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec/pod-template` (rank 173), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/pod-template` (rank 459), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/pod-template` (rank 57)
  - top 3: `content/en/docs/concepts/workloads/pods/_index.md#working-with-pods/pod-templates`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#how-to-update-objects`, `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`
- **syn-3dd2376119c259a2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.024, 2 labelled sections
  - fact: A StatefulSet should not specify a pod.Spec.TerminationGracePeriodSeconds of 0. [0 -> less than 5 (seconds)]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/statefulset.md#deployment-and-scaling-guarantees` (rank 102), `content/en/docs/tasks/run-application/force-delete-stateful-set-pod.md#delete-pods` (rank 41)
  - top 3: `content/en/docs/concepts/workloads/pods/pod-lifecycle.md#termination-of-pods`, `content/en/docs/concepts/containers/container-lifecycle-hooks.md#container-hooks/hook-handler-execution`, `content/en/docs/tasks/run-application/scale-stateful-set.md#troubleshooting/scaling-down-does-not-work-right`
- **syn-7c3029396a7a32d5-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.037, 2 labelled sections
  - fact: Kubernetes follows the v0.4.0 release of the CNI specification. [v0.4.0 -> v1.0.0]
  - missed in top 10: `content/en/docs/concepts/extend-kubernetes/compute-storage-net/network-plugins.md#_intro` (rank 49), `content/en/docs/setup/production-environment/windows/intro-windows-in-kubernetes.md#supported-functionality-and-limitations/limitations/networking-networking-limitations/cni-plugins` (rank 27)
  - top 3: `content/en/docs/tutorials/clusters/apparmor.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade.md#upgrading-control-plane-nodes/call-kubeadm-upgrade`, `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node`

### embed / diff

- **syn-5244a9da5798a54e-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.000, 1 labelled sections
  - fact: Configuring Pods from ConfigMaps/Secrets this way is available in Kubernetes v1.6 and later. [v1.6 -> v1.9]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#configure-all-key-value-pairs-in-a-configmap-as-container-environment-variables` (rank 2957)
  - top 3: `content/en/docs/reference/using-api/server-side-apply.md#_intro`, `content/en/docs/tasks/administer-cluster/kubelet-config-file.md#before-you-begin`, `content/en/docs/tasks/tls/certificate-rotation.md#before-you-begin`
- **syn-77fb46b50ea90775-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.006, 1 labelled sections
  - fact: The API server verifies service account tokens using the --service-account-key-file flag. [--service-account-key-file -> --service-account-verify-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 168)
  - top 3: `content/en/docs/reference/access-authn-authz/service-accounts-admin.md#service-account-automation/token-controller`, `content/en/docs/reference/access-authn-authz/bootstrap-tokens.md#configmap-signing`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-the-kubernetes-certificates-api/set-up-a-signer`
- **syn-91b605a5c653d3cd-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.007, 1 labelled sections
  - fact: By default, kubeadm pulls images from k8s.gcr.io. [k8s.gcr.io -> registry.k8s.io]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-static-pod-manifest-for-local-etcd` (rank 135)
  - top 3: `content/en/docs/concepts/containers/images.md#multi-architecture-images-with-image-indexes`, `content/en/docs/setup/production-environment/tools/kubeadm/create-cluster-kubeadm.md#limitations/platform-compatibility`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-config.md#kubeadm-config-images-pull`
- **syn-5244a9da5798a54e-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.010, 2 labelled sections
  - fact: Configuring Pods from ConfigMaps/Secrets this way is available in Kubernetes v1.6 and later. [v1.6 -> v1.3]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#configure-all-key-value-pairs-in-a-configmap-as-container-environment-variables` (rank 133), `content/en/docs/tasks/inject-data-application/distribute-credentials-secure.md#configure-all-key-value-pairs-in-a-secret-as-container-environment-variables` (rank 98)
  - top 3: `content/en/docs/tasks/inject-data-application/distribute-credentials-secure.md#whats-next`, `content/en/docs/tasks/configmap-secret/managing-secret-using-config-file.md#before-you-begin`, `content/en/docs/tasks/configmap-secret/managing-secret-using-kubectl.md#before-you-begin`
- **syn-7235783b92a3a8cf-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.012, 1 labelled sections
  - fact: kube-controller-manager uses --service-account-private-key-file to sign service account tokens. [--service-account-private-key-file -> --service-account-signing-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 85)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-the-kubernetes-certificates-api/set-up-a-signer`, `content/en/docs/reference/access-authn-authz/certificate-signing-requests.md#signing/control-plane-signer`, `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#a-note-to-cluster-administrators`
- **syn-da314cf22ab11f03-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.014, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> only `kind` and `metadata` (apiVersion is optional)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 955), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 1763), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 157), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 91), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 209), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 260), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 759), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 72)
  - top 3: `content/en/docs/tasks/job/parallel-processing-expansion.md#create-jobs-based-on-a-template/clean-up`, `content/en/docs/tasks/job/parallel-processing-expansion.md#use-advanced-template-parameters/clean-up`, `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#deleting-a-cron-job`
- **syn-40b6c287f0c42bd9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.024, 5 labelled sections
  - fact: Admission controller configuration files are referenced via the kube-apiserver flag --admission-control-config-file. [--admission-control-config-file -> --admission-plugin-config]
  - missed in top 10: `content/en/docs/concepts/policy/resource-quotas.md#limit-priority-class-consumption-by-default` (rank 80), `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/eventratelimit` (rank 128), `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/imagepolicywebhook/configuration-file-format` (rank 102), `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/podnodeselector/configuration-file-format` (rank 42), `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#experimenting-with-admission-webhooks/authenticate-apiservers` (rank 65)
  - top 3: `content/en/docs/reference/access-authn-authz/admission-controllers.md#how-do-i-turn-off-an-admission-controller`, `content/en/docs/reference/access-authn-authz/admission-controllers.md#how-do-i-turn-on-an-admission-controller`, `content/en/docs/reference/access-authn-authz/authorization.md#whats-next`
- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.035, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 29)
  - top 3: `content/en/docs/tasks/debug-application-cluster/resource-metrics-pipeline.md#the-metrics-api`, `content/en/docs/tasks/run-application/horizontal-pod-autoscale.md#support-for-metrics-apis`, `content/en/docs/setup/release/notes.md#v1200/whats-new-major-themes/pod-resource-metrics`
- **syn-d02c19499ced17de-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.036, 3 labelled sections
  - fact: Each node in the cluster must have at least 1 GiB of memory for the resource-management tasks. [at least 1 GiB of memory -> at least 4 GiB of memory]
  - missed in top 10: `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#before-you-begin` (rank 73), `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#create-a-pod-that-does-not-specify-any-memory-request-or-limit` (rank 28), `content/en/docs/tasks/administer-cluster/manage-resources/quota-memory-cpu-namespace.md#before-you-begin` (rank 74)
  - top 3: `content/en/docs/tasks/administer-cluster/manage-resources/memory-default-namespace.md#create-a-limitrange-and-a-pod`, `content/en/docs/tasks/administer-cluster/quota-api-object.md#clean-up`, `content/en/docs/tasks/administer-cluster/manage-resources/quota-pod-namespace.md#clean-up`
- **syn-21ff4351d3d09d60-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.037, 2 labelled sections
  - fact: For example, to build docs for Kubernetes 1.17, set K8S_RELEASE to 1.17. [1.17 -> 1.21]
  - missed in top 10: `content/en/docs/contribute/generate-ref-docs/kubectl.md#setting-build-variables` (rank 30), `content/en/docs/contribute/generate-ref-docs/kubernetes-api.md#generating-the-api-reference-docs/setting-build-variables` (rank 27)
  - top 3: `content/en/docs/contribute/generate-ref-docs/kubernetes-api.md#generating-the-api-reference-docs`, `content/en/docs/contribute/generate-ref-docs/kubernetes-api.md#_intro`, `content/en/docs/contribute/generate-ref-docs/contribute-upstream.md#editing-the-kubernetes-source-code`

### rrf / diff

- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.017, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 60)
  - top 3: `content/en/docs/tasks/debug-application-cluster/resource-metrics-pipeline.md#the-metrics-api`, `content/en/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins.md#monitoring-device-plugin-resources`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/aggregated-clusterroles/role-examples`
- **syn-da314cf22ab11f03-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.029, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> `apiVersion`, `kind`, `metadata`, and `metadata.namespace` (an explicit namespace is required)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 703), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 484), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 190), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 35), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 171), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 335), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 1454), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 73)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures/pod-backoff-failure-policy`, `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec/parallel-execution-for-jobs`
- **syn-77fb46b50ea90775-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.031, 1 labelled sections
  - fact: The API server verifies service account tokens using the --service-account-key-file flag. [--service-account-key-file -> --service-account-verify-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 32)
  - top 3: `content/en/docs/reference/access-authn-authz/service-accounts-admin.md#service-account-automation/token-controller`, `content/en/docs/reference/access-authn-authz/bootstrap-tokens.md#configmap-signing`, `content/en/docs/setup/release/notes.md#v1200-beta1/changes-by-kind/api-change`
- **syn-5244a9da5798a54e-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.035, 1 labelled sections
  - fact: Configuring Pods from ConfigMaps/Secrets this way is available in Kubernetes v1.6 and later. [v1.6 -> v1.9]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#configure-all-key-value-pairs-in-a-configmap-as-container-environment-variables` (rank 29)
  - top 3: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#experimenting-with-admission-webhooks/prerequisites`, `content/en/docs/tasks/manage-daemon/update-daemon-set.md#before-you-begin`, `content/en/docs/reference/access-authn-authz/admission-controllers.md#is-there-a-recommended-set-of-admission-controllers-to-use`
- **syn-d8b4b80b5b96e32e-conflicting** (new_knowledge, conflicting, human-verified): recall@10 0.000, RR 0.042, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready and reachable]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 24), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 76), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 79), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 88)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/service-topology.md#using-service-topology`, `content/en/docs/concepts/services-networking/service-topology.md#introduction`
- **syn-65dac7ef9f785675-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 3]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 23), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 38)
  - top 3: `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/concepts/workloads/controllers/replicaset.md#example`, `content/en/docs/concepts/workloads/controllers/deployment.md#scaling-a-deployment/proportional-scaling`
- **syn-7235783b92a3a8cf-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.048, 1 labelled sections
  - fact: kube-controller-manager uses --service-account-private-key-file to sign service account tokens. [--service-account-private-key-file -> --service-account-signing-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 21)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-the-kubernetes-certificates-api/set-up-a-signer`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#controllermanager-flags`, `content/en/docs/reference/access-authn-authz/certificate-signing-requests.md#signing/control-plane-signer`
- **syn-d8b4b80b5b96e32e-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.053, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready, serving, and draining]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 19), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 22), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 30), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 44)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/serving`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/ready`
- **syn-e217f43e0193bfbc-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.053, 4 labelled sections
  - fact: The cluster must have at least 1 CPU available to run the task examples. [at least 1 CPU -> at least 2 CPUs]
  - missed in top 10: `content/en/docs/tasks/administer-cluster/manage-resources/cpu-constraint-namespace.md#before-you-begin` (rank 39), `content/en/docs/tasks/administer-cluster/manage-resources/cpu-constraint-namespace.md#create-a-pod-that-does-not-specify-any-cpu-request-or-limit` (rank 22), `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#before-you-begin` (rank 21), `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#specify-a-cpu-request-and-a-cpu-limit` (rank 19)
  - top 3: `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#general-guidelines`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#example-scenario`, `content/en/docs/concepts/architecture/nodes.md#node-status/node-capacity`
- **syn-40b6c287f0c42bd9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.062, 5 labelled sections
  - fact: Admission controller configuration files are referenced via the kube-apiserver flag --admission-control-config-file. [--admission-control-config-file -> --admission-plugin-config]
  - missed in top 10: `content/en/docs/concepts/policy/resource-quotas.md#limit-priority-class-consumption-by-default` (rank 27), `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/eventratelimit` (rank 21), `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/imagepolicywebhook/configuration-file-format` (rank 36), `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/podnodeselector/configuration-file-format` (rank 19), `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#experimenting-with-admission-webhooks/authenticate-apiservers` (rank 16)
  - top 3: `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-are-they`, `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#what-are-admission-webhooks`, `content/en/docs/concepts/security/controlling-access.md#admission-control`

### bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum / diff

- **syn-65dac7ef9f785675-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 3]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 576), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 824)
  - top 3: `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#how-to-update-objects`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#how-apply-calculates-differences-and-merges-changes/merge-patch-calculation`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#default-field-values`
- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 507)
  - top 3: `content/en/docs/contribute/style/hugo-shortcodes/index.md#glossary/glossary-demo`, `content/en/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins.md#monitoring-device-plugin-resources`, `content/en/docs/contribute/style/hugo-shortcodes/index.md#glossary`
- **syn-d02c19499ced17de-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.011, 3 labelled sections
  - fact: Each node in the cluster must have at least 1 GiB of memory for the resource-management tasks. [at least 1 GiB of memory -> at least 2 GiB of memory]
  - missed in top 10: `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#before-you-begin` (rank 281), `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#create-a-pod-that-does-not-specify-any-memory-request-or-limit` (rank 95), `content/en/docs/tasks/administer-cluster/manage-resources/quota-memory-cpu-namespace.md#before-you-begin` (rank 530)
  - top 3: `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/eviction-thresholds`, `content/en/docs/setup/production-environment/windows/intro-windows-in-kubernetes.md#supported-functionality-and-limitations/limitations/compute-compute-limitations/memory-reservations-and-handling`, `content/en/docs/tasks/administer-cluster/out-of-resource.md#best-practices/schedulable-resources-and-eviction-policies`
- **syn-e217f43e0193bfbc-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.011, 4 labelled sections
  - fact: The cluster must have at least 1 CPU available to run the task examples. [at least 1 CPU -> at least 2 CPUs]
  - missed in top 10: `content/en/docs/tasks/administer-cluster/manage-resources/cpu-constraint-namespace.md#before-you-begin` (rank 377), `content/en/docs/tasks/administer-cluster/manage-resources/cpu-constraint-namespace.md#create-a-pod-that-does-not-specify-any-cpu-request-or-limit` (rank 92), `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#before-you-begin` (rank 167), `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#specify-a-cpu-request-and-a-cpu-limit` (rank 100)
  - top 3: `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#specify-a-cpu-request-that-is-too-big-for-your-nodes`, `content/en/docs/setup/production-environment/windows/intro-windows-in-kubernetes.md#supported-functionality-and-limitations/limitations/compute-compute-limitations/memory-reservations-and-handling`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#example-scenario`
- **syn-65dac7ef9f785675-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.012, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 2]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 81), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 308)
  - top 3: `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/concepts/workloads/controllers/replicaset.md#example`, `content/en/docs/concepts/workloads/controllers/deployment.md#updating-a-deployment`
- **syn-d8b4b80b5b96e32e-conflicting** (new_knowledge, conflicting, human-verified): recall@10 0.000, RR 0.016, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready and reachable]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 62), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 377), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 414), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1899)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/distribution-of-endpointslices`, `content/en/docs/concepts/services-networking/service.md#virtual-ips-and-service-proxies/iptables-proxy-mode`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`
- **syn-da314cf22ab11f03-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.017, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> `apiVersion`, `kind`, `metadata`, and `metadata.namespace` (an explicit namespace is required)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 489), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 317), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 883), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 889), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 774), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 1518), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 937), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 60)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures/pod-backoff-failure-policy`, `content/en/docs/concepts/workloads/controllers/job.md#clean-up-finished-jobs-automatically/ttl-mechanism-for-finished-jobs`
- **syn-d8b4b80b5b96e32e-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.035, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready, serving, and draining]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 29), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 43), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 211), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 51)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/distribution-of-endpointslices`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/serving`
- **syn-76ae39944736e1d9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.048, 4 labelled sections
  - fact: The EndpointSlice ready condition is never true when a Pod is terminating. [NEVER `true` when a Pod is terminating -> `ready` is `true` for a terminating Pod as long as the Pod's Ready condition remains True]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/ready` (rank 28), `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/serving` (rank 21), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 256), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 317)
  - top 3: `content/en/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes.md#protect-slow-starting-containers-with-startup-probes`, `content/en/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes.md#define-readiness-probes`, `content/en/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes.md#_intro`
- **syn-77fb46b50ea90775-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.048, 1 labelled sections
  - fact: The API server verifies service account tokens using the --service-account-key-file flag. [--service-account-key-file -> --service-account-verify-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 21)
  - top 3: `content/en/docs/reference/access-authn-authz/service-accounts-admin.md#service-account-automation/token-controller`, `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#create-a-certificate-signing-request`, `content/en/docs/setup/release/notes.md#v1200-beta1/changes-by-kind/api-change`

### rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum / diff

- **syn-77fb46b50ea90775-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.004, 1 labelled sections
  - fact: The API server verifies service account tokens using the --service-account-key-file flag. [--service-account-key-file -> --service-account-verify-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 224)
  - top 3: `content/en/docs/reference/access-authn-authz/service-accounts-admin.md#service-account-automation/token-controller`, `content/en/docs/tasks/configure-pod-container/configure-service-account.md#service-account-issuer-discovery`, `content/en/docs/reference/access-authn-authz/bootstrap-tokens.md#configmap-signing`
- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.005, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 182)
  - top 3: `content/en/docs/tasks/debug-application-cluster/resource-metrics-pipeline.md#the-metrics-api`, `content/en/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins.md#monitoring-device-plugin-resources`, `content/en/docs/setup/release/notes.md#v1200/whats-new-major-themes/pod-resource-metrics`
- **syn-49c5fb7014eaf1e4-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.007, 1 labelled sections
  - fact: The bootstrap token is provided to kubeadm init and join using the --token flag. [--token -> --bootstrap-token]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/configure-tls-bootstrapping-for-node-joining/create-a-bootstrap-token` (rank 135)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/configure-tls-bootstrapping-for-node-joining`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init-phase.md#kubeadm-init-phase-bootstrap-token`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#discovering-what-cluster-ca-to-trust/token-based-discovery-without-ca-pinning`
- **syn-7235783b92a3a8cf-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.013, 1 labelled sections
  - fact: kube-controller-manager uses --service-account-private-key-file to sign service account tokens. [--service-account-private-key-file -> --service-account-signing-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 79)
  - top 3: `content/en/docs/setup/release/notes.md#v1200-beta1/changes-by-kind/api-change`, `content/en/docs/tasks/tls/manual-rotation-of-ca-certificates.md#rotate-the-ca-certificates-manually`, `content/en/docs/reference/access-authn-authz/authentication.md#authentication-strategies/service-account-tokens`
- **syn-86def7428f6b197f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.014, 1 labelled sections
  - fact: kubeadm bootstrap tokens expire after 24 hours by default. [24 hours -> 8 hours]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/configure-tls-bootstrapping-for-node-joining/create-a-bootstrap-token` (rank 72)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/adding-windows-nodes.md#getting-started-adding-a-windows-node-to-your-cluster/joining-a-windows-worker-node/run-kubeadm-to-join-the-node`, `content/en/docs/reference/access-authn-authz/bootstrap-tokens.md#_intro`, `content/en/docs/tasks/administer-cluster/kubeadm/adding-windows-nodes.md#getting-started-adding-a-windows-node-to-your-cluster/joining-a-windows-worker-node/run-kubeadm-to-join-the-node~2`
- **syn-da314cf22ab11f03-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.029, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> `apiVersion`, `kind`, `metadata`, and `metadata.namespace` (an explicit namespace is required)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 703), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 484), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 190), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 35), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 171), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 335), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 1454), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 73)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures/pod-backoff-failure-policy`, `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec/parallel-execution-for-jobs`
- **syn-5badc5f6710bd411-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.033, 1 labelled sections
  - fact: Environment variable values can reference other variables using the $(VAR_NAME) syntax. [$(VAR_NAME) -> ${VAR_NAME}]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#use-configmap-defined-environment-variables-in-pod-commands` (rank 30)
  - top 3: `content/en/docs/tasks/inject-data-application/define-environment-variable-container.md#whats-next`, `content/en/docs/tutorials/configuration/configure-java-microservice/configure-java-microservice.md#before-you-begin/creating-kubernetes-configmaps-secrets`, `content/en/docs/concepts/overview/working-with-objects/kubernetes-objects.md#understanding-kubernetes-objects/required-fields`
- **syn-d8b4b80b5b96e32e-conflicting** (new_knowledge, conflicting, human-verified): recall@10 0.000, RR 0.042, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready and reachable]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 24), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 76), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 79), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 88)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/service-topology.md#using-service-topology`, `content/en/docs/concepts/services-networking/service-topology.md#introduction`
- **syn-65dac7ef9f785675-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 3]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 23), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 38)
  - top 3: `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/concepts/workloads/controllers/replicaset.md#example`, `content/en/docs/concepts/workloads/controllers/deployment.md#scaling-a-deployment/proportional-scaling`
- **syn-9e460748692f30b4-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 2 labelled sections
  - fact: kubeadm phases can be skipped using the --skip-phases flag. [--skip-phases -> --omit-phases]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#using-init-phases-with-kubeadm` (rank 23), `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#using-join-phases-with-kubeadm` (rank 24)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-join-phases-internal-design/preflight-checks`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-reset-phase.md#_intro`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#whats-next`
