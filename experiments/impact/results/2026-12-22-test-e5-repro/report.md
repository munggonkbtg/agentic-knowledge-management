# Impact finding: results

Split `test`; 4158 sections; 315 events, 230 with labels (the others are not scored); 69 events have a `diff` query different from `full`.

Every number is a mean over events. recall@k: share of an event's labelled sections in the top k. doc_recall@k: share of its labelled documents with a section in the top k. MRR: mean reciprocal rank of the first labelled section. Interval: 95 % bootstrap over events (seed 13).

Graph variants are named `<base>+<edges>/n<seeds>/h<hops>/d<decay>`; the graph is the knowledge base before the upload, reached from the base method's best sections (experiments/impact/graph.py).

- code_commit: `d06902bee9f678e96bccff52c2900ebdcf7924dc`
- dataset_commit: `63ed108d40d3458d868d2329b4244f849eaae5ad`
- config: `config/exp_impact_e5.yaml`
- config_sha256: `d056613f8341ddbd6ae5fc6ac50073aab978bbf9f55a36dcfc5f8a9fbfaebdf6`
- seed: `13`
- embedding_model: `intfloat/multilingual-e5-large@3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3`

Method settings:

```json
{
 "embed": {
  "model": "intfloat/multilingual-e5-large",
  "revision": "3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3",
  "dtype": "float32",
  "max_tokens": 512,
  "query_pieces": 3021,
  "seconds": 5.0,
  "encode_seconds": 0.0,
  "texts": 2804,
  "cached": 2804,
  "embedded": 0
 },
 "graph": {
  "related_criterion": "top_k:5",
  "files": {
   "edges_structural.jsonl": 6430,
   "edges_related.jsonl": 292421,
   "edges_depends_within.jsonl": null,
   "edges_depends_cross.jsonl": null
  },
  "edges": {
   "REFERENCES": 2272,
   "RELATED": 15996,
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
| embed/full | 230 | 0.525 (0.477–0.573) | 0.403 (0.354–0.451) | 0.650 (0.601–0.697) | 0.772 (0.730–0.813) | 0.461 (0.413–0.512) | 0.783 | 0.130 |
| embed/diff | 230 | 0.626 (0.579–0.676) | 0.490 (0.441–0.542) | 0.744 (0.702–0.784) | 0.836 (0.800–0.871) | 0.541 (0.490–0.592) | 0.845 | 0.146 |
| rrf/full | 230 | 0.659 (0.615–0.702) | 0.489 (0.443–0.538) | 0.771 (0.730–0.812) | 0.845 (0.809–0.882) | 0.579 (0.528–0.629) | 0.862 | 0.164 |
| rrf/diff | 230 | 0.739 (0.698–0.778) | 0.604 (0.559–0.652) | 0.846 (0.809–0.880) | 0.925 (0.902–0.947) | 0.673 (0.626–0.719) | 0.903 | 0.176 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/full | 230 | 0.653 (0.609–0.699) | 0.509 (0.461–0.556) | 0.764 (0.722–0.807) | 0.857 (0.821–0.893) | 0.582 (0.531–0.634) | 0.863 | 0.162 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/diff | 230 | 0.744 (0.702–0.784) | 0.619 (0.574–0.664) | 0.842 (0.806–0.876) | 0.906 (0.878–0.933) | 0.673 (0.625–0.719) | 0.917 | 0.176 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 230 | 0.651 (0.608–0.694) | 0.488 (0.442–0.536) | 0.763 (0.723–0.805) | 0.856 (0.821–0.889) | 0.577 (0.526–0.627) | 0.853 | 0.162 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 230 | 0.727 (0.688–0.767) | 0.599 (0.555–0.646) | 0.821 (0.784–0.858) | 0.887 (0.857–0.916) | 0.680 (0.633–0.727) | 0.895 | 0.174 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 230 | 0.567 (0.520–0.616) | 0.422 (0.374–0.472) | 0.699 (0.653–0.744) | 0.835 (0.798–0.873) | 0.454 (0.406–0.504) | 0.834 | 0.137 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 230 | 0.670 (0.625–0.717) | 0.541 (0.492–0.591) | 0.785 (0.744–0.824) | 0.898 (0.868–0.927) | 0.574 (0.523–0.628) | 0.886 | 0.153 |

## Paired against the strongest baseline without a graph

Baseline: the best recall@10 among the methods without a graph, on this split and query. Difference: method minus baseline, mean over the same events, 95 % bootstrap interval. p: two-sided sign-flip test, 10000 flips, not corrected for the number of comparisons.

| method / query | baseline | recall@10 difference (95%), p, better / worse | recall@50 difference (95%), p, better / worse | reciprocal_rank difference (95%), p, better / worse |
|---|---|---|---|---|
| bm25/full | rrf | -0.112 (-0.148..-0.078), p=0.0001, 13 / 69 | -0.066 (-0.098..-0.036), p=0.0001, 7 / 41 | -0.094 (-0.135..-0.054), p=0.0001, 42 / 116 |
| bm25/diff | rrf | -0.054 (-0.093..-0.016), p=0.0084, 25 / 60 | -0.056 (-0.082..-0.034), p=0.0001, 4 / 34 | -0.070 (-0.114..-0.026), p=0.0017, 44 / 91 |
| embed/full | rrf | -0.134 (-0.179..-0.090), p=0.0001, 22 / 80 | -0.073 (-0.107..-0.039), p=0.0002, 13 / 45 | -0.118 (-0.163..-0.074), p=0.0001, 49 / 113 |
| embed/diff | rrf | -0.113 (-0.153..-0.073), p=0.0001, 18 / 69 | -0.090 (-0.119..-0.060), p=0.0001, 9 / 49 | -0.132 (-0.175..-0.087), p=0.0001, 32 / 111 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/full | rrf | -0.006 (-0.021..+0.009), p=0.4778, 11 / 14 | +0.012 (-0.010..+0.036), p=0.2999, 21 / 16 | +0.004 (-0.006..+0.013), p=0.4571, 45 / 31 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/diff | rrf | +0.005 (-0.013..+0.024), p=0.5818, 14 / 13 | -0.020 (-0.043..+0.004), p=0.0935, 15 / 21 | -0.000 (-0.013..+0.012), p=0.9734, 35 / 32 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | rrf | -0.008 (-0.017..-0.001), p=0.1232, 0 / 4 | +0.011 (-0.007..+0.030), p=0.3130, 6 / 5 | -0.002 (-0.007..+0.001), p=0.5454, 20 / 9 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | rrf | -0.011 (-0.032..+0.008), p=0.2761, 6 / 11 | -0.038 (-0.061..-0.018), p=0.0001, 0 / 13 | +0.007 (-0.013..+0.029), p=0.5343, 14 / 14 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | rrf | -0.092 (-0.127..-0.058), p=0.0001, 13 / 57 | -0.009 (-0.039..+0.018), p=0.5428, 17 / 25 | -0.125 (-0.168..-0.082), p=0.0001, 39 / 120 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | rrf | -0.068 (-0.105..-0.031), p=0.0005, 18 / 53 | -0.027 (-0.050..-0.007), p=0.0132, 11 / 23 | -0.099 (-0.143..-0.054), p=0.0001, 40 / 98 |

## Human-checked labels only

| method / query | events | recall@10 (95%) | recall@5 (95%) | recall@20 (95%) | recall@50 (95%) | MRR (95%) | doc_recall@10 | precision@10 |
|---|---|---|---|---|---|---|---|---|
| bm25/full | 30 | 0.620 (0.498–0.737) | 0.438 (0.313–0.563) | 0.738 (0.617–0.849) | 0.771 (0.650–0.872) | 0.472 (0.344–0.611) | 0.827 | 0.130 |
| bm25/diff | 30 | 0.770 (0.661–0.872) | 0.627 (0.494–0.754) | 0.854 (0.761–0.933) | 0.866 (0.771–0.944) | 0.644 (0.515–0.770) | 0.927 | 0.153 |
| embed/full | 30 | 0.427 (0.300–0.566) | 0.304 (0.178–0.449) | 0.661 (0.533–0.794) | 0.792 (0.678–0.894) | 0.352 (0.223–0.489) | 0.816 | 0.097 |
| embed/diff | 30 | 0.643 (0.515–0.769) | 0.516 (0.361–0.669) | 0.817 (0.706–0.911) | 0.869 (0.786–0.944) | 0.538 (0.389–0.685) | 0.910 | 0.127 |
| rrf/full | 30 | 0.716 (0.598–0.826) | 0.532 (0.411–0.656) | 0.788 (0.682–0.889) | 0.854 (0.759–0.937) | 0.518 (0.389–0.659) | 0.843 | 0.150 |
| rrf/diff | 30 | 0.799 (0.699–0.888) | 0.704 (0.599–0.806) | 0.866 (0.767–0.949) | 0.916 (0.827–0.983) | 0.689 (0.559–0.827) | 0.877 | 0.163 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/full | 30 | 0.693 (0.571–0.809) | 0.532 (0.417–0.656) | 0.827 (0.717–0.922) | 0.886 (0.803–0.958) | 0.519 (0.392–0.656) | 0.867 | 0.143 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/diff | 30 | 0.777 (0.667–0.877) | 0.666 (0.548–0.782) | 0.877 (0.788–0.950) | 0.903 (0.822–0.967) | 0.683 (0.551–0.825) | 0.944 | 0.157 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 30 | 0.704 (0.588–0.820) | 0.521 (0.400–0.643) | 0.777 (0.667–0.879) | 0.860 (0.764–0.944) | 0.520 (0.392–0.660) | 0.832 | 0.147 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 30 | 0.788 (0.689–0.880) | 0.671 (0.554–0.782) | 0.821 (0.726–0.910) | 0.871 (0.778–0.950) | 0.688 (0.557–0.825) | 0.893 | 0.160 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 30 | 0.660 (0.517–0.788) | 0.422 (0.281–0.563) | 0.771 (0.658–0.872) | 0.838 (0.739–0.927) | 0.459 (0.323–0.604) | 0.843 | 0.140 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 30 | 0.760 (0.647–0.861) | 0.572 (0.431–0.710) | 0.838 (0.744–0.922) | 0.899 (0.806–0.972) | 0.625 (0.485–0.763) | 0.921 | 0.153 |

## recall@10 by event type (source | upload_as | classification)

| method / query | synthetic|existing_knowledge_update|superseding | synthetic|new_knowledge|conflicting | synthetic|new_knowledge|superseding |
|---|---|---|---|
| (events) | 69 | 73 | 88 |
| bm25/full | 0.453 | 0.618 | 0.562 |
| bm25/diff | 0.913 | 0.618 | 0.562 |
| embed/full | 0.341 | 0.562 | 0.639 |
| embed/diff | 0.678 | 0.562 | 0.639 |
| rrf/full | 0.561 | 0.737 | 0.671 |
| rrf/diff | 0.826 | 0.737 | 0.671 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/full | 0.553 | 0.730 | 0.668 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum/diff | 0.855 | 0.730 | 0.668 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 0.534 | 0.737 | 0.671 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 0.788 | 0.737 | 0.671 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 0.511 | 0.623 | 0.565 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 0.854 | 0.623 | 0.565 |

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

- **syn-5244a9da5798a54e-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.001, 1 labelled sections
  - fact: Configuring Pods from ConfigMaps/Secrets this way is available in Kubernetes v1.6 and later. [v1.6 -> v1.9]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#configure-all-key-value-pairs-in-a-configmap-as-container-environment-variables` (rank 752)
  - top 3: `content/en/docs/tasks/manage-daemon/update-daemon-set.md#before-you-begin`, `content/en/docs/tasks/tools/install-kubectl.md#before-you-begin`, `content/en/docs/tasks/tls/certificate-rotation.md#before-you-begin`
- **syn-77fb46b50ea90775-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 1 labelled sections
  - fact: The API server verifies service account tokens using the --service-account-key-file flag. [--service-account-key-file -> --service-account-verify-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 602)
  - top 3: `content/en/docs/reference/access-authn-authz/service-accounts-admin.md#service-account-automation/token-controller`, `content/en/docs/tasks/administer-cluster/access-cluster-api.md#accessing-the-kubernetes-api/accessing-the-api-from-within-a-pod/without-using-a-proxy`, `content/en/docs/concepts/configuration/secret.md#types-of-secret/service-account-token-secrets`
- **syn-7235783b92a3a8cf-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.003, 1 labelled sections
  - fact: kube-controller-manager uses --service-account-private-key-file to sign service account tokens. [--service-account-private-key-file -> --service-account-signing-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 364)
  - top 3: `content/en/docs/reference/access-authn-authz/certificate-signing-requests.md#signing/control-plane-signer`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-the-kubernetes-certificates-api/set-up-a-signer`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#controllermanager-flags`
- **syn-3f74b8297f156a41-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.004, 2 labelled sections
  - fact: A StorageClass is marked default with the annotation storageclass.kubernetes.io/is-default-class set to true. [storageclass.kubernetes.io/is-default-class -> storageclass.kubernetes.io/default]
  - missed in top 10: `content/en/docs/concepts/storage/dynamic-provisioning.md#defaulting-behavior` (rank 280), `content/en/docs/concepts/storage/persistent-volumes.md#persistentvolumeclaims/class` (rank 222)
  - top 3: `content/en/docs/setup/release/notes.md#v1200-beta0/downloads-for-v1200-beta0/source-code`, `content/en/docs/setup/release/notes.md#v1200-alpha1/downloads-for-v1200-alpha1/source-code`, `content/en/docs/setup/release/notes.md#v1200-rc0/downloads-for-v1200-rc0/source-code`
- **syn-9b29eb35dfa91043-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.005, 1 labelled sections
  - fact: CertificateSigningRequests belong to the `certificates.k8s.io` API group. [certificates.k8s.io -> csr.k8s.io]
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#_intro` (rank 201)
  - top 3: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#create-a-certificate-signing-request-object-to-send-to-the-kubernetes-api`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-the-necessary-certificates`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-external-ca/create-certificate-signing-requests-csr`
- **syn-9b29eb35dfa91043-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.008, 2 labelled sections
  - fact: CertificateSigningRequests belong to the `certificates.k8s.io` API group. [certificates.k8s.io -> csr.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/certificate-signing-requests.md#authorization` (rank 132), `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#_intro` (rank 165)
  - top 3: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#approving-certificate-signing-requests`, `content/en/docs/reference/access-authn-authz/certificate-signing-requests.md#approval-or-rejection/approval-or-rejection-using-kubectl`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-the-kubernetes-certificates-api/approve-certificate-signing-requests-csr`
- **syn-b9b6ab86c9eefffb-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.014, 3 labelled sections
  - fact: The pod CIDR is set by passing the --pod-network-cidr flag to kubeadm. [--pod-network-cidr -> --cluster-pod-subnet]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/create-cluster-kubeadm.md#instructions/initializing-your-control-plane-node` (rank 112), `content/en/docs/setup/production-environment/tools/kubeadm/create-cluster-kubeadm.md#instructions/installing-a-pod-network-add-on` (rank 373), `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 71)
  - top 3: `content/en/docs/reference/kubectl/cheatsheet.md#whats-next`, `content/en/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins.md#whats-next`, `content/en/docs/tasks/tools/_index.md#kubeadm`
- **syn-d8b4b80b5b96e32e-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.017, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready, serving, and draining]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 111), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 100), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 59), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1697)
  - top 3: `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#enabling-endpointslices`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/serving`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/ready`
- **syn-da314cf22ab11f03-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.019, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> only `kind` and `metadata` (apiVersion is optional)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 277), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 879), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 74), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 53), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 100), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 80), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 802), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 55)
  - top 3: `content/en/docs/tasks/access-application-cluster/create-external-load-balancer.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/limit-storage-consumption.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/securing-a-cluster.md#before-you-begin`
- **syn-4e3d9440b97b8600-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.021, 2 labelled sections
  - fact: The well-known zone label is topology.kubernetes.io/zone. [topology.kubernetes.io/zone -> topology.kubernetes.io/availability-zone]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/topology-information` (rank 310), `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/noderestriction` (rank 48)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/_index.md#whats-next`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#whats-next`, `content/en/docs/setup/production-environment/container-runtimes.md#container-runtimes/docker`

### rrf / diff

- **syn-d8b4b80b5b96e32e-conflicting** (new_knowledge, conflicting, human-verified): recall@10 0.000, RR 0.016, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready and reachable]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 62), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 413), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 297), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1947)
  - top 3: `content/en/docs/concepts/services-networking/service.md#virtual-ips-and-service-proxies/iptables-proxy-mode`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/service.md#virtual-ips-and-service-proxies/ipvs-proxy-mode`
- **syn-d8b4b80b5b96e32e-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.023, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready, serving, and draining]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 163), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 71), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 43), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1593)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/serving`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/distribution-of-endpointslices`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`
- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.024, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 41)
  - top 3: `content/en/docs/tasks/debug-application-cluster/resource-metrics-pipeline.md#the-metrics-api`, `content/en/docs/tasks/service-catalog/install-service-catalog-using-helm.md#enable-rbac`, `content/en/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins.md#monitoring-device-plugin-resources`
- **syn-77fb46b50ea90775-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.025, 1 labelled sections
  - fact: The API server verifies service account tokens using the --service-account-key-file flag. [--service-account-key-file -> --service-account-verify-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 40)
  - top 3: `content/en/docs/reference/access-authn-authz/service-accounts-admin.md#service-account-automation/token-controller`, `content/en/docs/tasks/tls/manual-rotation-of-ca-certificates.md#rotate-the-ca-certificates-manually`, `content/en/docs/setup/release/notes.md#v1200-beta1/changes-by-kind/api-change`
- **syn-65dac7ef9f785675-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.026, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 3]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 39), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 59)
  - top 3: `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/concepts/scheduling-eviction/assign-pod-node.md#affinity-and-anti-affinity/inter-pod-affinity-and-anti-affinity/more-practical-use-cases/always-co-located-in-the-same-node`, `content/en/docs/concepts/workloads/controllers/deployment.md#writing-a-deployment-spec/selector`
- **syn-9b29eb35dfa91043-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.027, 1 labelled sections
  - fact: CertificateSigningRequests belong to the `certificates.k8s.io` API group. [certificates.k8s.io -> csr.k8s.io]
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#_intro` (rank 37)
  - top 3: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#create-a-certificate-signing-request-object-to-send-to-the-kubernetes-api`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/referring-to-resources`, `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb`
- **syn-7235783b92a3a8cf-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.029, 1 labelled sections
  - fact: kube-controller-manager uses --service-account-private-key-file to sign service account tokens. [--service-account-private-key-file -> --service-account-signing-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 35)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-static-pod-manifests-for-control-plane-components/controller-manager`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#controllermanager-flags`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-the-kubernetes-certificates-api/set-up-a-signer`
- **syn-5244a9da5798a54e-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.037, 1 labelled sections
  - fact: Configuring Pods from ConfigMaps/Secrets this way is available in Kubernetes v1.6 and later. [v1.6 -> v1.9]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#configure-all-key-value-pairs-in-a-configmap-as-container-environment-variables` (rank 27)
  - top 3: `content/en/docs/tasks/manage-daemon/update-daemon-set.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/configure-upgrade-etcd.md#upgrading-and-rolling-back-etcd-clusters`, `content/en/docs/tasks/administer-cluster/coredns.md#upgrading-coredns`
- **syn-9b29eb35dfa91043-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.038, 2 labelled sections
  - fact: CertificateSigningRequests belong to the `certificates.k8s.io` API group. [certificates.k8s.io -> csr.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/certificate-signing-requests.md#authorization` (rank 26), `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#_intro` (rank 80)
  - top 3: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#create-a-certificate-signing-request-object-to-send-to-the-kubernetes-api`, `content/en/docs/reference/access-authn-authz/certificate-signing-requests.md#request-signing-process`, `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#approving-certificate-signing-requests`
- **syn-da314cf22ab11f03-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> `apiVersion`, `kind`, `metadata`, and `metadata.namespace` (an explicit namespace is required)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 53), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 204), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 38), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 33), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 52), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 100), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 846), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 23)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures/pod-backoff-failure-policy`, `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures`

### bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum / diff

- **syn-da314cf22ab11f03-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.003, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> `apiVersion`, `kind`, `metadata`, and `metadata.namespace` (an explicit namespace is required)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 510), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 343), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 894), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 900), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 787), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 1525), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 947), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 582)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures/pod-backoff-failure-policy`, `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec/parallel-execution-for-jobs`
- **syn-9b29eb35dfa91043-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.004, 1 labelled sections
  - fact: CertificateSigningRequests belong to the `certificates.k8s.io` API group. [certificates.k8s.io -> csr.k8s.io]
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#_intro` (rank 255)
  - top 3: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#create-a-certificate-signing-request-object-to-send-to-the-kubernetes-api`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#securing-your-installation-even-more/turning-off-auto-approval-of-node-client-certificates`, `content/en/docs/reference/access-authn-authz/admission-controllers.md#what-does-each-admission-controller-do/certificatesigning`
- **syn-65dac7ef9f785675-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.005, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 3]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 625), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 201)
  - top 3: `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#how-to-update-objects`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#default-field-values`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#how-apply-calculates-differences-and-merges-changes/merge-patch-calculation`
- **syn-d8b4b80b5b96e32e-conflicting** (new_knowledge, conflicting, human-verified): recall@10 0.000, RR 0.007, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready and reachable]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 133), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 509), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 544), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1919)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/distribution-of-endpointslices`, `content/en/docs/concepts/services-networking/service.md#virtual-ips-and-service-proxies/iptables-proxy-mode`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`
- **syn-65dac7ef9f785675-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.020, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 2]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 172), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 51)
  - top 3: `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/concepts/workloads/controllers/replicaset.md#non-template-pod-acquisitions`, `content/en/docs/concepts/workloads/controllers/replicaset.md#example`
- **syn-da314cf22ab11f03-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.022, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> only `kind` and `metadata` (apiVersion is optional)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 78), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 450), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 238), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 251), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 310), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 326), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 355), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 46)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#running-an-example-job`, `content/en/docs/concepts/workloads/controllers/job.md#clean-up-finished-jobs-automatically/ttl-mechanism-for-finished-jobs`
- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.030, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 33)
  - top 3: `content/en/docs/contribute/style/hugo-shortcodes/index.md#glossary/glossary-demo`, `content/en/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins.md#monitoring-device-plugin-resources`, `content/en/docs/contribute/style/hugo-shortcodes/index.md#glossary`
- **syn-d8b4b80b5b96e32e-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.032, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready, serving, and draining]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 31), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 279), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 280), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 156)
  - top 3: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/distribution-of-endpointslices`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions/serving`
- **syn-e217f43e0193bfbc-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.036, 4 labelled sections
  - fact: The cluster must have at least 1 CPU available to run the task examples. [at least 1 CPU -> at least 2 CPUs]
  - missed in top 10: `content/en/docs/tasks/administer-cluster/manage-resources/cpu-constraint-namespace.md#before-you-begin` (rank 422), `content/en/docs/tasks/administer-cluster/manage-resources/cpu-constraint-namespace.md#create-a-pod-that-does-not-specify-any-cpu-request-or-limit` (rank 28), `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#before-you-begin` (rank 230), `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#specify-a-cpu-request-and-a-cpu-limit` (rank 32)
  - top 3: `content/en/docs/tasks/configure-pod-container/assign-cpu-resource.md#specify-a-cpu-request-that-is-too-big-for-your-nodes`, `content/en/docs/setup/production-environment/windows/intro-windows-in-kubernetes.md#supported-functionality-and-limitations/limitations/compute-compute-limitations/memory-reservations-and-handling`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#general-guidelines`
- **syn-d02c19499ced17de-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.037, 3 labelled sections
  - fact: Each node in the cluster must have at least 1 GiB of memory for the resource-management tasks. [at least 1 GiB of memory -> at least 2 GiB of memory]
  - missed in top 10: `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#before-you-begin` (rank 380), `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#create-a-pod-that-does-not-specify-any-memory-request-or-limit` (rank 27), `content/en/docs/tasks/administer-cluster/manage-resources/quota-memory-cpu-namespace.md#before-you-begin` (rank 602)
  - top 3: `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/eviction-thresholds`, `content/en/docs/setup/production-environment/windows/intro-windows-in-kubernetes.md#supported-functionality-and-limitations/limitations/compute-compute-limitations/memory-reservations-and-handling`, `content/en/docs/tasks/administer-cluster/out-of-resource.md#known-issues/kubelet-may-not-observe-memory-pressure-right-away`

### rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum / diff

- **syn-d02c19499ced17de-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.006, 3 labelled sections
  - fact: Each node in the cluster must have at least 1 GiB of memory for the resource-management tasks. [at least 1 GiB of memory -> at least 2 GiB of memory]
  - missed in top 10: `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#before-you-begin` (rank 484), `content/en/docs/tasks/administer-cluster/manage-resources/memory-constraint-namespace.md#create-a-pod-that-does-not-specify-any-memory-request-or-limit` (rank 175), `content/en/docs/tasks/administer-cluster/manage-resources/quota-memory-cpu-namespace.md#before-you-begin` (rank 790)
  - top 3: `content/en/docs/setup/production-environment/windows/intro-windows-in-kubernetes.md#supported-functionality-and-limitations/limitations/compute-compute-limitations/memory-reservations-and-handling`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/eviction-thresholds`, `content/en/docs/tasks/administer-cluster/out-of-resource.md#node-oom-behavior`
- **syn-da314cf22ab11f03-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.008, 8 labelled sections
  - fact: A Kubernetes object config needs apiVersion, kind, and metadata fields. [`apiVersion`, `kind`, and `metadata` -> `apiVersion`, `kind`, `metadata`, and `metadata.namespace` (an explicit namespace is required)]
  - missed in top 10: `content/en/docs/concepts/services-networking/ingress.md#the-ingress-resource` (rank 146), `content/en/docs/concepts/services-networking/network-policies.md#the-networkpolicy-resource` (rank 272), `content/en/docs/concepts/workloads/controllers/daemonset.md#writing-a-daemonset-spec/required-fields` (rank 137), `content/en/docs/concepts/workloads/controllers/job.md#writing-a-job-spec` (rank 132), `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest` (rank 145), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec` (rank 187), `content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md#specifying-a-structural-schema` (rank 888), `content/en/docs/tasks/job/automated-tasks-with-cron-jobs.md#writing-a-cron-job-spec` (rank 124)
  - top 3: `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures/pod-backoff-failure-policy`, `content/en/docs/concepts/workloads/controllers/job.md#job-termination-and-cleanup`, `content/en/docs/concepts/workloads/controllers/job.md#handling-pod-and-container-failures`
- **syn-77fb46b50ea90775-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.015, 1 labelled sections
  - fact: The API server verifies service account tokens using the --service-account-key-file flag. [--service-account-key-file -> --service-account-verify-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 66)
  - top 3: `content/en/docs/reference/access-authn-authz/service-accounts-admin.md#service-account-automation/token-controller`, `content/en/docs/reference/access-authn-authz/bootstrap-tokens.md#configmap-signing`, `content/en/docs/tasks/configure-pod-container/configure-service-account.md#service-account-token-volume-projection`
- **syn-9b29eb35dfa91043-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.018, 1 labelled sections
  - fact: CertificateSigningRequests belong to the `certificates.k8s.io` API group. [certificates.k8s.io -> csr.k8s.io]
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#_intro` (rank 56)
  - top 3: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#create-a-certificate-signing-request-object-to-send-to-the-kubernetes-api`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/referring-to-resources`, `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb`
- **syn-d8b4b80b5b96e32e-conflicting** (new_knowledge, conflicting, human-verified): recall@10 0.000, RR 0.026, 4 labelled sections
  - fact: EndpointSlice conditions are ready, serving, and terminating. [ready, serving, and terminating -> ready and reachable]
  - missed in top 10: `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources/conditions` (rank 38), `content/en/docs/setup/release/notes.md#v1200-beta2/changes-by-kind/api-change` (rank 495), `content/en/docs/setup/release/notes.md#v1200/changes-by-kind/api-change` (rank 389), `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#api-fields` (rank 1961)
  - top 3: `content/en/docs/concepts/services-networking/service.md#virtual-ips-and-service-proxies/iptables-proxy-mode`, `content/en/docs/concepts/services-networking/service.md#virtual-ips-and-service-proxies/ipvs-proxy-mode`, `content/en/docs/concepts/services-networking/endpoint-slices.md#endpointslice-resources`
- **syn-7235783b92a3a8cf-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.028, 1 labelled sections
  - fact: kube-controller-manager uses --service-account-private-key-file to sign service account tokens. [--service-account-private-key-file -> --service-account-signing-key-file]
  - missed in top 10: `content/en/docs/setup/release/notes.md#v1200/urgent-upgrade-notes/no-really-you-must-read-this-before-you-upgrade` (rank 36)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-static-pod-manifests-for-control-plane-components/controller-manager`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#controllermanager-flags`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#renew-certificates-with-the-kubernetes-certificates-api/set-up-a-signer`
- **syn-65dac7ef9f785675-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.030, 2 labelled sections
  - fact: If .spec.replicas is not specified, it defaults to 1. [1 -> 3]
  - missed in top 10: `content/en/docs/concepts/workloads/controllers/replicaset.md#writing-a-replicaset-manifest/replicas` (rank 39), `content/en/docs/concepts/workloads/controllers/replicationcontroller.md#writing-a-replicationcontroller-spec/multiple-replicas` (rank 33)
  - top 3: `content/en/docs/concepts/workloads/controllers/deployment.md#creating-a-deployment`, `content/en/docs/concepts/scheduling-eviction/assign-pod-node.md#affinity-and-anti-affinity/inter-pod-affinity-and-anti-affinity/more-practical-use-cases/always-co-located-in-the-same-node`, `content/en/docs/concepts/workloads/controllers/statefulset.md#components`
- **syn-6524498149807709-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.036, 2 labelled sections
  - fact: The system:authenticated group matches/includes all authenticated users. [system:authenticated -> system:all-authenticated]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/abac.md#policy-file-format` (rank 38), `content/en/docs/reference/access-authn-authz/authentication.md#authentication-strategies` (rank 28)
  - top 3: `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-binding-creation-or-update`, `content/en/docs/concepts/policy/pod-security-policy.md#authorizing-policies/via-rbac`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding/clusterrolebinding-example`
- **syn-76ca7fe723ab7278-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.042, 1 labelled sections
  - fact: Component metrics are exposed on the /metrics endpoint of the HTTP server. [/metrics -> /metrics/prometheus]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#monitoring-admission-webhooks/admission-webhook-metrics` (rank 24)
  - top 3: `content/en/docs/tasks/debug-application-cluster/resource-metrics-pipeline.md#the-metrics-api`, `content/en/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins.md#monitoring-device-plugin-resources`, `content/en/docs/tasks/service-catalog/install-service-catalog-using-helm.md#enable-rbac`
- **syn-2a854cfa8c839c7e-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 3 labelled sections
  - fact: Using a PodSecurityPolicy requires the use verb on the podsecuritypolicies resource. [use verb -> bind verb]
  - missed in top 10: `content/en/docs/concepts/policy/pod-security-policy.md#authorizing-policies` (rank 81), `content/en/docs/concepts/policy/pod-security-policy.md#example/create-a-policy-and-a-pod` (rank 24), `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb` (rank 23)
  - top 3: `content/en/docs/concepts/policy/pod-security-policy.md#authorizing-policies/via-rbac`, `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-binding-creation-or-update`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/aggregated-clusterroles`
