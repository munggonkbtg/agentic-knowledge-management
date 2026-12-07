// The two layout extensions ship without type information.
declare module "cytoscape-fcose" {
  import type cytoscape from "cytoscape";

  const fcose: cytoscape.Ext;
  export default fcose;
}

declare module "cytoscape-dagre" {
  import type cytoscape from "cytoscape";

  const dagre: cytoscape.Ext;
  export default dagre;
}
