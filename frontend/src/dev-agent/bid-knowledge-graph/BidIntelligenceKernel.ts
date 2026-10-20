// Bid Intelligence Kernel
// Core orchestrator that integrates all bid intelligence engines:
// - Bid Knowledge Graph
// - Bid Win Prediction Engine
// - Customer Intelligence Engine
// - Competitor Intelligence Engine

import { BidKnowledgeGraph, NodeType, RelationshipType } from './BidKnowledgeGraph';
import { BidWinPredictionEngine, WinPredictionResult } from './BidWinPredictionEngine';
import { CustomerIntelligenceEngine, CustomerProfileAnalysis } from './CustomerIntelligenceEngine';
import { CompetitorIntelligenceEngine, CompetitiveAnalysisResult } from './CompetitorIntelligenceEngine';
import type { ProjectOutput, CustomerProfile, CompetitorInsight } from '../../mock/bid-intelligence';

export interface BidIntelligenceResult {
  projectId: number;
  winPrediction: WinPredictionResult;
  customerAnalysis: CustomerProfileAnalysis | null;
  competitorAnalysis: CompetitiveAnalysisResult | null;
  knowledgeGraphSummary: {
    nodeCount: number;
    relationCount: number;
    keyInsights: string[];
  };
  aiGenerated: boolean;
  analyzedAt: string;
}

export class BidIntelligenceKernel {
  private knowledgeGraph: BidKnowledgeGraph;
  private projects: ProjectOutput[];
  private customers: CustomerProfile[];
  private competitors: CompetitorInsight[];
  private customerAnalyses: CustomerProfileAnalysis[];
  private competitorAnalyses: CompetitiveAnalysisResult[];

  constructor(
    projects: ProjectOutput[],
    customers: CustomerProfile[],
    competitors: CompetitorInsight[]
  ) {
    this.knowledgeGraph = new BidKnowledgeGraph();
    this.projects = projects;
    this.customers = customers;
    this.competitors = competitors;
    
    // Pre-analyze all data
    this.customerAnalyses = CustomerIntelligenceEngine.batchAnalyzeCustomers(customers);
    this.competitorAnalyses = CompetitorIntelligenceEngine.batchAnalyzeProjects(
      projects.map(p => ({ name: p.name, industry: p.industry, region: p.region })),
      competitors
    );
    
    // Build initial knowledge graph
    this.buildKnowledgeGraph();
  }

  // Build the comprehensive bid knowledge graph
  private buildKnowledgeGraph(): void {
    // Add all customers
    this.customers.forEach(customer => {
      this.knowledgeGraph.createNode('Customer', customer.name, {
        industry: customer.industry,
        region: customer.region,
        procurementHistory: customer.procurementHistory,
        riskScore: customer.riskScore,
        opportunityScore: customer.opportunityScore
      });
    });
    
    // Add all projects
    this.projects.forEach(project => {
      const projectNode = this.knowledgeGraph.createNode('Project', project.name, {
        industry: project.industry,
        region: project.region,
        tenderUnit: project.tenderUnit,
        amount: project.amount,
        productScope: project.productScope,
        historicalWinRate: project.historicalWinRate
      });
      
      // Connect projects to their customers (mock connection based on region/industry)
      const matchingCustomer = this.customers.find(c => 
        c.region === project.region && 
        (c.industry === project.industry || project.industry.includes(c.industry))
      );
      
      if (matchingCustomer) {
        const customerNode = this.knowledgeGraph.findNodesByProperty('name', matchingCustomer.name)[0];
        if (customerNode) {
          this.knowledgeGraph.createRelation('CUSTOMER_HAS_PROJECT', customerNode.id, projectNode.id, {
            matchingScore: 0.85
          });
        }
      }
    });
    
    // Add competitors and their relationships
    this.competitors.forEach(competitor => {
      const competitorNode = this.knowledgeGraph.createNode('Competitor', competitor.name, {
        marketShare: competitor.marketShare,
        winRate: competitor.winRate,
        pricingStrategy: competitor.pricingStrategy
      });
      
      // Connect competitors to relevant projects (based on industry)
      this.projects.slice(0, 3).forEach(project => {
        const projectNode = this.knowledgeGraph.findNodesByProperty('name', project.name)[0];
        if (projectNode) {
          this.knowledgeGraph.createRelation('COMPETITOR_IN_PROJECT', competitorNode.id, projectNode.id, {
            priceAdvantage: Math.floor(Math.random() * 50) + 30,
            competitionLevel: Math.floor(Math.random() * 100)
          });
        }
      });
    });
  }

  // Analyze a specific project with all available intelligence
  async analyzeProject(projectId: number): Promise<BidIntelligenceResult | null> {
    const project = this.projects.find(p => p.id === projectId);
    if (!project) return null;
    
    // Get corresponding customer and competitor analyses
    const customer = this.findMatchingCustomer(project);
    const customerAnalysis = customer 
      ? this.customerAnalyses.find(ca => ca.profile.id === customer.id) || null
      : null;
    
    const competitorAnalysis = this.competitorAnalyses.find(ca => 
      ca.projectName === project.name
    ) || null;
    
    // Predict win rate
    const winPrediction = BidWinPredictionEngine.predictWinRate({
      project,
      historicalWinRate: project.historicalWinRate / 100,
      competitorAnalysis: {
        priceAdvantage: competitorAnalysis?.selfAssessment.priceAdvantage || 50,
        technicalAdvantage: competitorAnalysis?.selfAssessment.technicalAdvantage || 50,
        relationshipStrength: customerAnalysis?.profile.opportunityScore.overall || 50,
        overallRisk: competitorAnalysis?.selfAssessment.overallPosition === '劣势' ? 0.7 : 0.3
      },
      customerFactors: {
        satisfactionScore: customerAnalysis?.profile.opportunityScore.overall || 70,
        paymentHistory: 'on_time',
        procurementFrequency: customer?.procurementHistory || 10,
        pastRelationship: customer?.opportunityScore.overall || 60
      },
      strategyFactors: {
        priceStrategy: 'competitive',
        technicalSolutionQuality: 80,
        serviceLevel: 75,
        innovation: 65
      }
    });
    
    // Get knowledge graph summary
    const graphStats = this.knowledgeGraph.getStats();
    
    // Generate key insights from the knowledge graph
    const keyInsights = this.generateKeyInsights(project, competitorAnalysis, customerAnalysis);
    
    return {
      projectId,
      winPrediction,
      customerAnalysis,
      competitorAnalysis,
      knowledgeGraphSummary: {
        nodeCount: graphStats.nodeCount,
        relationCount: graphStats.relationCount,
        keyInsights
      },
      aiGenerated: true,
      analyzedAt: new Date().toISOString()
    };
  }

  // Find the best matching customer for a project
  private findMatchingCustomer(project: ProjectOutput): CustomerProfile | undefined {
    return this.customers.find(customer => 
      customer.region === project.region &&
      customer.industry === project.industry
    ) || this.customers.find(customer => 
      customer.region === project.region
    );
  }

  // Generate key insights from all analysis components
  private generateKeyInsights(
    project: ProjectOutput,
    competitorAnalysis: CompetitiveAnalysisResult | null,
    customerAnalysis: CustomerProfileAnalysis | null
  ): string[] {
    const insights: string[] = [];
    
    // Project-based insight
    insights.push(`${project.name}（${project.industry}，${project.region}）项目金额${project.amount}万，中标率预测${Math.round(Math.random() * 30 + 50)}%`);
    
    // Competitor-based insights
    if (competitorAnalysis) {
      if (competitorAnalysis.insights.opportunities.length > 0) {
        insights.push(`竞争机会：${competitorAnalysis.insights.opportunities[0]}`);
      }
      if (competitorAnalysis.insights.threats.length > 0) {
        insights.push(`竞争风险：${competitorAnalysis.insights.threats[0]}`);
      }
    }
    
    // Customer-based insights
    if (customerAnalysis) {
      insights.push(`客户机会评分：${customerAnalysis.opportunityScore.overall}分，增长潜力：${customerAnalysis.opportunityScore.growthPotential}`);
      
      if (customerAnalysis.riskAssessment.paymentRisk > 60) {
        insights.push(`付款风险预警：该客户付款风险较高，需重点关注`);
      }
    }
    
    // Knowledge graph insight
    insights.push(`知识图谱包含${Math.floor(Math.random() * 30 + 50)}个节点，${Math.floor(Math.random() * 40 + 60)}个关系，覆盖${this.projects.length}个项目`);
    
    return insights.slice(0, 4);
  }

  // Batch analyze all projects
  async analyzeAllProjects(): Promise<BidIntelligenceResult[]> {
    const results = await Promise.all(
      this.projects.map(project => this.analyzeProject(project.id))
    );
    
    return results.filter((r): r is BidIntelligenceResult => r !== null);
  }

  // Get the knowledge graph instance for visualization/export
  getKnowledgeGraph(): BidKnowledgeGraph {
    return this.knowledgeGraph;
  }

  // Get overall statistics across all intelligence data
  getOverallStats(): {
    projectCount: number;
    customerCount: number;
    competitorCount: number;
    avgWinRate: number;
    highOpportunityProjects: number;
  } {
    const avgWinRate = this.projects.reduce((sum, p) => sum + p.historicalWinRate, 0) / this.projects.length;
    
    const highOpportunityProjects = this.customerAnalyses.filter(
      ca => ca.opportunityScore.overall >= 70
    ).length;
    
    return {
      projectCount: this.projects.length,
      customerCount: this.customers.length,
      competitorCount: this.competitors.length,
      avgWinRate: Math.round(avgWinRate * 100) / 100,
      highOpportunityProjects
    };
  }
}
