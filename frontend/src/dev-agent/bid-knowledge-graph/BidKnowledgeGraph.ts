// Bid Knowledge Graph - Core knowledge relationship model
// Defines 8 node types and 7 relationship types for the bid intelligence system

export type NodeType = 'Customer' | 'Industry' | 'Tender' | 'Project' | 'Product' | 'Competitor' | 'Strategy' | 'Experience';
export type RelationshipType = 
  'CUSTOMER_HAS_TENDER' | 
  'CUSTOMER_HAS_PROJECT' | 
  'PROJECT_USES_PRODUCT' | 
  'PROJECT_HAS_STRATEGY' | 
  'PROJECT_HAS_EXPERIENCE' | 
  'TENDER_INDUSTRY' | 
  'COMPETITOR_IN_PROJECT';

export interface KnowledgeNode {
  id: string;
  type: NodeType;
  name: string;
  properties: Record<string, any>;
  aiGenerated: boolean;
  createdAt: string;
}

export interface KnowledgeRelation {
  id: string;
  type: RelationshipType;
  from: string;
  to: string;
  properties: Record<string, any>;
  aiGenerated: boolean;
  createdAt: string;
}

export class BidKnowledgeGraph {
  private nodes: Map<string, KnowledgeNode>;
  private relations: Map<string, KnowledgeRelation>;
  private nextNodeId: number;
  private nextRelationId: number;

  constructor() {
    this.nodes = new Map();
    this.relations = new Map();
    this.nextNodeId = 1;
    this.nextRelationId = 1;
  }

  // Create a new node in the knowledge graph
  createNode(type: NodeType, name: string, properties: Record<string, any> = {}): KnowledgeNode {
    const node: KnowledgeNode = {
      id: `node_${this.nextNodeId++}`,
      type,
      name,
      properties,
      aiGenerated: true,
      createdAt: new Date().toISOString()
    };
    
    this.nodes.set(node.id, node);
    return node;
  }

  // Create a new relationship between two nodes
  createRelation(type: RelationshipType, fromId: string, toId: string, properties: Record<string, any> = {}): KnowledgeRelation {
    if (!this.nodes.has(fromId)) throw new Error(`From node ${fromId} does not exist`);
    if (!this.nodes.has(toId)) throw new Error(`To node ${toId} does not exist`);
    
    const relation: KnowledgeRelation = {
      id: `rel_${this.nextRelationId++}`,
      type,
      from: fromId,
      to: toId,
      properties,
      aiGenerated: true,
      createdAt: new Date().toISOString()
    };
    
    this.relations.set(relation.id, relation);
    return relation;
  }

  // Get a node by ID
  getNode(id: string): KnowledgeNode | undefined {
    return this.nodes.get(id);
  }

  // Get a relationship by ID
  getRelation(id: string): KnowledgeRelation | undefined {
    return this.relations.get(id);
  }

  // Get all nodes of a specific type
  getNodesByType(type: NodeType): KnowledgeNode[] {
    return Array.from(this.nodes.values()).filter(node => node.type === type);
  }

  // Get all relationships of a specific type
  getRelationsByType(type: RelationshipType): KnowledgeRelation[] {
    return Array.from(this.relations.values()).filter(rel => rel.type === type);
  }

  // Get all relationships involving a node
  getRelationsForNode(nodeId: string): KnowledgeRelation[] {
    return Array.from(this.relations.values()).filter(rel => rel.from === nodeId || rel.to === nodeId);
  }

  // Find nodes by property match
  findNodesByProperty(key: string, value: any): KnowledgeNode[] {
    return Array.from(this.nodes.values()).filter(node => 
      node.properties[key] === value
    );
  }

  // Update node properties
  updateNode(id: string, properties: Partial<KnowledgeNode['properties']>): boolean {
    const node = this.nodes.get(id);
    if (!node) return false;
    
    node.properties = { ...node.properties, ...properties };
    return true;
  }

  // Update relationship properties
  updateRelation(id: string, properties: Partial<KnowledgeRelation['properties']>): boolean {
    const relation = this.relations.get(id);
    if (!relation) return false;
    
    relation.properties = { ...relation.properties, ...properties };
    return true;
  }

  // Delete a node and all its relationships
  deleteNode(id: string): boolean {
    if (!this.nodes.has(id)) return false;
    
    // Delete all relationships involving this node
    this.relations.forEach((relation, key) => {
      if (relation.from === id || relation.to === id) {
        this.relations.delete(key);
      }
    });
    
    // Delete the node
    return this.nodes.delete(id);
  }

  // Delete a relationship
  deleteRelation(id: string): boolean {
    return this.relations.delete(id);
  }

  // Get the full graph for visualization/analysis
  getGraph(): { nodes: KnowledgeNode[], relations: KnowledgeRelation[] } {
    return {
      nodes: Array.from(this.nodes.values()),
      relations: Array.from(this.relations.values())
    };
  }

  // Clear the entire graph
  clear(): void {
    this.nodes.clear();
    this.relations.clear();
    this.nextNodeId = 1;
    this.nextRelationId = 1;
  }

  // Get statistics about the graph
  getStats(): { nodeCount: number, relationCount: number, typeDistribution: Record<NodeType, number> } {
    const distribution: Record<NodeType, number> = {
      Customer: 0, Industry: 0, Tender: 0, Project: 0, Product: 0, Competitor: 0, Strategy: 0, Experience: 0
    };
    
    this.nodes.forEach(node => {
      distribution[node.type]++;
    });
    
    return {
      nodeCount: this.nodes.size,
      relationCount: this.relations.size,
      typeDistribution: distribution
    };
  }
}
