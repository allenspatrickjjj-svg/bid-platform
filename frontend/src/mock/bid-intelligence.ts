// Bid Intelligence Mock Data Generator
// This file generates deterministic mock data for the Bid Intelligence modules

export interface CustomerProfile {
  id: number;
  name: string;
  industry: string;
  region: string;
  procurementHistory: number;
  preferredProducts: string[];
  riskScore: number;
  opportunityScore: number;
  lastInteraction: string;
}

export interface CompetitorInsight {
  id: number;
  name: string;
  marketShare: number;
  strengths: string[];
  weaknesses: string[];
  pricingStrategy: string;
  winRate: number;
  recentProjects: number;
}

export interface ProjectOutput {
  id: number;
  name: string;
  industry: string;
  region: string;
  tenderUnit: string;
  amount: number;
  productScope: string;
  technicalFeatures: string;
  winningStrategy: string;
  historicalWinRate: number;
  competitorAnalysis: string;
}

export interface BidPredictionResult {
  projectId: number;
  winRate: number;
  confidence: number;
  strengthFactors: string[];
  riskFactors: string[];
  improvementSuggestions: string[];
  aiGenerated: boolean;
  createdAt: string;
}

// Generate deterministic mock data using a fixed seed
const SEED = 12345;

// Simple pseudorandom number generator
function pseudoRandom(seed: number) {
  let current = seed;
  return function() {
    current = (current * 1103515245 + 12345) & 0x7fffffff;
    return current / 0x7fffffff;
  };
}

const random = pseudoRandom(SEED);

// Generate 50 customer profiles
export function generateCustomerProfiles(): CustomerProfile[] {
  const industries = ['智慧城市', '政务信息化', '医疗健康', '教育', '金融', '交通', '能源', '制造业'];
  const regions = ['华东', '华北', '华南', '西南', '西北', '东北', '华中'];
  
  const customers: CustomerProfile[] = [];
  for (let i = 1; i <= 50; i++) {
    const industryIndex = Math.floor(random() * industries.length);
    const regionIndex = Math.floor(random() * regions.length);
    
    customers.push({
      id: i,
      name: `客户${i}`,
      industry: industries[industryIndex],
      region: regions[regionIndex],
      procurementHistory: Math.floor(random() * 50) + 1,
      preferredProducts: [
        `产品${Math.floor(random() * 10) + 1}`,
        `产品${Math.floor(random() * 10) + 1}`,
        `产品${Math.floor(random() * 10) + 1}`
      ].slice(0, Math.floor(random() * 3) + 1),
      riskScore: Math.floor(random() * 100),
      opportunityScore: Math.floor(random() * 100),
      lastInteraction: new Date(Date.now() - Math.floor(random() * 30 * 24 * 60 * 60 * 1000)).toISOString().split('T')[0]
    });
  }
  
  return customers;
}

// Generate 20 competitor insights
export function generateCompetitorInsights(): CompetitorInsight[] {
  const competitorNames = ['科技A', '科技B', '科技C', '科技D', '科技E', '科技F', '科技G', '科技H', '科技I', '科技J'];
  const strategies = ['高端定价', '市场扩张', '差异化竞争', '低价策略', '技术领先'];
  
  const competitors: CompetitorInsight[] = [];
  for (let i = 1; i <= 20; i++) {
    const nameIndex = Math.floor(random() * competitorNames.length);
    const strategyIndex = Math.floor(random() * strategies.length);
    
    competitors.push({
      id: i,
      name: competitorNames[nameIndex],
      marketShare: parseFloat((random() * 40 + 5).toFixed(1)),
      strengths: [
        '技术优势', '品牌影响力', '客户资源', '价格优势', '服务能力'
      ].slice(0, Math.floor(random() * 3) + 1),
      weaknesses: [
        '产品单一', '市场覆盖不足', '研发投入低', '团队规模小', '服务响应慢'
      ].slice(0, Math.floor(random() * 3) + 1),
      pricingStrategy: strategies[strategyIndex],
      winRate: parseFloat((random() * 60 + 20).toFixed(1)),
      recentProjects: Math.floor(random() * 10) + 1
    });
  }
  
  return competitors;
}

// Generate 100 project outputs
export function generateProjectOutputs(): ProjectOutput[] {
  const industries = ['智慧城市', '政务信息化', '医疗健康', '教育', '金融', '交通', '能源', '制造业'];
  const regions = ['华东', '华北', '华南', '西南', '西北', '东北', '华中'];
  
  const projects: ProjectOutput[] = [];
  for (let i = 1; i <= 100; i++) {
    const industryIndex = Math.floor(random() * industries.length);
    const regionIndex = Math.floor(random() * regions.length);
    
    projects.push({
      id: i,
      name: `项目${i}`,
      industry: industries[industryIndex],
      region: regions[regionIndex],
      tenderUnit: `招标单位${Math.floor(random() * 20) + 1}`,
      amount: parseFloat((random() * 800 + 100).toFixed(0)),
      productScope: `产品范围${Math.floor(random() * 10) + 1}`,
      technicalFeatures: ['微服务架构', '低代码平台', '边缘计算', 'AI技术', '大数据处理'][Math.floor(random() * 5)],
      winningStrategy: ['差异化技术优势', '本地化服务保障', '价格优势', '客户关系', '综合实力'][Math.floor(random() * 5)],
      historicalWinRate: parseFloat((random() * 50 + 30).toFixed(1)),
      competitorAnalysis: `竞争对手分析：${generateCompetitorInsights()[Math.floor(random() * 20)].name}，${['价格竞争激烈', '技术差距', '服务差异化'][Math.floor(random() * 3)]}`
    });
  }
  
  return projects;
}

// Generate bid prediction results for each project
export function generateBidPredictionResults(projects: ProjectOutput[]): BidPredictionResult[] {
  const predictions: BidPredictionResult[] = [];
  
  for (const project of projects) {
    const baseWinRate = 50 + (project.amount / 1000) * 10;
    const winRate = parseFloat((Math.min(95, Math.max(20, baseWinRate + (random() * 20 - 10)))).toFixed(1));
    
    predictions.push({
      projectId: project.id,
      winRate,
      confidence: parseFloat((random() * 30 + 70).toFixed(1)),
      strengthFactors: [
        `项目规模匹配度: ${Math.floor(random() * 30 + 70)}%`,
        `历史经验匹配: ${Math.floor(random() * 30 + 70)}%`,
        `技术优势: ${Math.floor(random() * 20 + 80)}分`
      ].slice(0, Math.floor(random() * 3) + 1),
      riskFactors: [
        `价格竞争风险: ${Math.floor(random() * 100)}%`,
        `技术差距风险: ${Math.floor(random() * 100)}%`,
        `交付能力风险: ${Math.floor(random() * 100)}%`
      ].slice(0, Math.floor(random() * 3) + 1),
      improvementSuggestions: [
        '优化价格策略，提升竞争力',
        '强化技术方案，突出差异化优势',
        '完善服务保障体系，增强客户信任',
        '加强与招标单位的沟通，了解真实需求'
      ].slice(0, Math.floor(random() * 4) + 1),
      aiGenerated: true,
      createdAt: new Date().toISOString()
    });
  }
  
  return predictions;
}

// Export all mock data
export const mockData = {
  customers: generateCustomerProfiles(),
  competitors: generateCompetitorInsights(),
  projects: generateProjectOutputs(),
  predictions: [] as BidPredictionResult[]
};

// Initialize predictions
mockData.predictions = generateBidPredictionResults(mockData.projects);
