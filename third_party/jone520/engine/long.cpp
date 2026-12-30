// A persistent slow trajectory and a shorter trajectory that exchanges modules
// with the main one. The old-branch veto never applies to the slow trajectory.
#define main archive_main
#include "restart.cpp"
#undef main
struct Dual : Population {
    unique_ptr<GC> mate;
    vector<Graph> initial;
    Graph prime,champ,far;
    struct Stats {int tries=0;double score=0;};
    static const int K=5;
    Stats feedback[K];
    int quiet=0,changes=0,cycles=0,active=0,found=0;
    ll crossed=0,distinct=0;
    double spent=0;
    Dual(const Puzzle&p,u64 s):Population(p,s),mate(new GC(p,s*5279+17)){
        mate->oDeep=mate->oH=1;mate->oM=188;mate->oRmCap=9;
        mate->rbShare=.48;mate->reuseRm=false;mate->detAdds=0;
    }
    int novelty(const Graph&g) const{
        int d=g.n;for(auto&v:initial)d=min(d,g.dist(v));
        return d;
    }
    int action(){
        if(cycles<K)return cycles;
        double z=-1e18;int b=0;
        for(int i=0;i<K;i++){
            auto h=feedback[i];
            double x=h.score/max(1,h.tries)+1.8*sqrt(log(1.+cycles)/(h.tries+1))+.12*rng.u();
            if(x>z){z=x;b=i;}
        }
        return b;
    }
    Graph foreign(const Graph&g,int arm){
        auto&v=(arm==1||arm==4||bank.a.size()<2)?initial:bank.a;
        int b=0;double z=-1e20;
        for(int i=0;i<(int)v.size();++i){
            auto&h=v[i];int d=g.dist(h);
            if(d<3)continue;
            double u=clamp(rng.u(),1e-8,1.-1e-8);
            double val=(arm==1?.103:arm==4?.06:.021)*min(d,130)
                           -max(0,h.n-baseLen)-log(-log(u))-.12*h.episodes;
            if(val>z){z=val;b=i;}
        }
        v[b].episodes++;return v[b];
    }
    void registerPoint(const Graph&g){
        evaluate(g);
        if(g.n<champ.n){champ=g;emit("SET",g);}
        if(g.n<=baseLen+2)frontier.store(g,rng);
        if(g.n<=baseLen+3)bank.store(g,rng);
        if(g.n<=baseLen+7&&g.dist(root)>baseLen/4)remote.store(g,rng);
    }
    Graph top(GC&v){
        if(!temp->loadSet(v.curSetOrdered()))abort();
        ++snapshot;temp->pruneAll(-1);
        Graph g(*temp,++origin);registerPoint(g);return g;
    }
    // Periodic minimum-cost splice. Perturbed, directed cuts also propose
    // children with a different parent for at least one shared intermediate.
    Child pairwise(const Graph&a,const Graph&b,int arm,int ntry,double debt){
        double begin=clk();
        Splice cut(a,b);Child w;double z=1e12;
        set<vector<u64>> unique;
        for(int k=0;k<ntry;k++){
            auto x=cut.one(rng,k?12+int(rng(76)):0,k?1+int(rng(4)):0);++splices;
            int added=min(x.fromA,x.fromB);
            if(!added||(int)x.values.size()>baseLen+16||!unique.insert(x.values).second)continue;
            ++crossed;if(!repair(x,a,b,baseLen+17))continue;
            ++valid;
            temp->pruneAll(-1);
            Graph g(*temp,++origin);
            int d=min(g.dist(a),g.dist(b));if(d>0)++distinct;
            registerPoint(g);
            if(d<2)continue;
            double over=g.n-baseLen;
            int fresh=novelty(g);
            double loss=max(0.,over-debt)+.14*max(0.,debt-over)-.055*min(48,fresh)
                        -.05*min(d,40)+(arm==1?-.032*min(g.dist(a),110):0)+.35*rng.u();
            if(loss>=z)continue;
            z=loss;w=x;w.values=g.seq;
        }
        if(w.values.empty()){
            if(arm==1&&b.n<=baseLen+8)w.values=b.seq;
            else w.values=a.seq;
        }
        if(debt>=1){
            unordered_set<u64> have(w.values.begin(),w.values.end());
            for(u64 x:a.seq)if(!have.count(x)&&rng(2))w.ban.push_back(x);
        }
        spent+=clk()-begin;return w;
    }
    Graph excursion(const Child&c,double seconds){
        GC&w=*mate;if(!w.loadSet(c.values))abort();
        w.nlAge=1<<30;w.best=w.startLen=w.cost();w.bestSet=w.curSetOrdered();
        w.oldBranch.clear();w.oldBranch.insert(c.ban.begin(),c.ban.end());
        vector<u64> fixed;
        for(u64 v:c.locks){
            int s=w.look(v);if(s<0||!w.removable(s)||s==w.one)continue;
            w.isT[s]=true;w.setRemM(s);fixed.push_back(v);++locked;
        }
        w.touchR();int steps=clamp(int(seconds/.24),7,220);
        int cnt=fixed.size(),hold=max(1,steps/4);
        Graph g=top(w);int startN=w.cost();
        double begin=clk(),stop=min(end,begin+seconds);
        double hi=.26+.75*rng.u(),lo=.004;
        if(startN>=baseLen+4)hi=1.4;
        for(int j=0;j<steps;j++){
            while(!fixed.empty()&&j*cnt>=int(cnt-fixed.size()+1)*hold){
                int u=w.look(fixed.back());if(u<0||!w.isT[u])abort();
                fixed.pop_back();w.isT[u]=false;w.setRemM(u);w.touchR();
            }
            if(j>=hold&&!w.oldBranch.empty())w.oldBranch.clear();
            double now=clk();if(now>=stop)break;
            double dt=begin+(stop-begin)*(j+1)/steps-now;
            if(dt<.0001)continue;
            auto t=[&](int i){return hi*pow(lo/hi,pow(double(i)/steps,.78));};
            w.coolLoop(now,dt,t(j),t(j+1));
            auto h=top(w);
            if(h.n<g.n||(h.n==g.n&&novelty(h)>=novelty(g)&&rng(3)))g=h;
        }
        int retain=0;for(auto v:c.locks)retain+=g.has(v);
        printf("RUN %d %.4f 1 %.4f %d %d %d %d %d %d %d %d %d %d\n",
               gen,when(),clk()-begin,startN,startN,g.n,w.cost(),g.dist(root),c.fromA,c.fromB,cnt,retain,limit);
        return g;
    }
    void resetMain(const Graph&g){
        if(!loadSet(g.seq))abort();
        nlAge=1<<30;best=startLen=cost();bestSet=curSetOrdered();
    }
    void optimize(int budget,int known,int variant,double secs,double segment,const vector<vector<u64>>&input){
        start=clk();end=start+secs;mode=variant;baseLen=limit=budget;goal=known;
        for(auto&v:input){
            if(!temp->loadSet(v))abort();
            Graph g(*temp,++origin);
            if(!initial.size()){root=champ=prime=g;bestRaw=g.n;}
            initial.push_back(g);registerPoint(g);
        }
        far=foreign(root,1);
        printf("INIT %d %d %zu %zu\n",baseLen,goal,bank.a.size(),frontier.a.size());fflush(stdout);
        resetMain(prime);
        auto temperature=[&](double f){double hi=(mode==6?.77:.44);return hi*pow(.0016/hi,pow(min(1.,f),.83));};
        double tStart=clk();int n=max(1,int(round(secs/segment)));
        for(gen=1;gen<=n&&clk()<end-.03;gen++){
            double waveStart=clk(),stop=tStart+(end-tStart)*gen/n;
            int arm=action();++cycles;
            auto a=arm==3?frontier.a[choose(frontier.a)]:prime;
            auto b=arm==2?far:foreign(a,arm);
            double debt=arm==1?4:arm==3?2:arm==4?1:0;
            auto c=pairwise(a,b,arm,96,debt);
            auto g=excursion(c,max(.004,(stop-waveStart)*(mode==6?.33:.215)));
            double gain=clamp(double(c.values.size())-g.n,-2.,2.)*.21+max(-1.5,1.-(g.n-baseLen))+.03*min(30,novelty(g));
            feedback[arm].tries++;feedback[arm].score+=gain;
            if(g.dist(root)>root.n/5&&(g.n<=far.n||rng(5)==0))far=g;
            Graph prior=prime;
            // Preserve the long trajectory unless a rare cold-stage handoff
            // is explicitly selected or the other trajectory was shorter.
            bool replace=g.n<prime.n&&(g.n<=baseLen||prime.n>baseLen+2);
            if(mode==6&&quiet>=3&&g.n==prime.n&&g.dist(prime)>12&&rng(3)==0)replace=true;
            if(replace){resetMain(g);++changes;prime=g;}
            double begin=clk();int nSlice=clamp(int((stop-begin)/.24),4,400);
            Graph recent=prime;int shortN=INT_MAX;
            for(int j=0;j<nSlice;j++){
                double now=clk();if(now>=stop)break;
                double sl=begin+(stop-begin)*(j+1)/nSlice-now;
                if(sl<.0001)continue;
                double fr=(gen-1+j/double(nSlice))/n;
                coolLoop(now,sl,temperature(fr),temperature(fr+1./nSlice/n));
                Graph z=top(*this);
                if(z.n<shortN||(z.n==shortN&&rng(4)==0)){shortN=z.n;recent=z;}
                if(j%5==2||j+1==nSlice){
                    const auto donor=(j%15==2?g:foreign(z,0));
                    pairwise(z,donor,0,15,0);
                }
            }
            prime=recent;
            quiet=prime.dist(prior)<8&&prime.n>=prior.n?quiet+1:0;
            if(prime.n<limit)evaluate(prime,true);
            emit("SET",prime);
            printf("RUN %d %.4f 2 %.4f %d %d %d %d %d 0 0 0 0 %d\n",gen,when(),clk()-begin,prior.n,prior.n,prime.n,cost(),prime.dist(root),limit);
            printf("DUAL %d %d %.4f %d %d %d %.4f %d %d %d %d %lld %lld %lld %.4f\n",gen,arm,when(),a.n,b.n,g.n,gain,prime.n,novelty(prime),quiet,changes,splices,valid,distinct,spent);fflush(stdout);
        }
        for(auto&g:frontier.a){emit("END",g);if(g.n<limit)evaluate(g,true);}
        printf("DONE %.4f %d %d %lld %lld %lld %lld %lld %lld %lld %lld\n",when(),limit,bestRaw,nAdd+mate->nAdd,nRb+mate->nRb,splices,valid,locked,snapshot,planned,nMiss+nBad+mate->nMiss+mate->nBad);fflush(stdout);
    }
};
int main(){
    gCpuClk=true;auto db=loadPuzzles("data/puzzles.csv");
    string k;u64 seed;int mode,limit,goal,count;double seconds,segment;
    while(cin>>k>>seed>>mode>>limit>>goal>>seconds>>segment>>count){
        vector<vector<u64>> inputs(count);
        for(auto&v:inputs){int n;cin>>n;v.resize(n);for(auto&x:v)cin>>x;}
        auto w=make_unique<Dual>(db.at(k),seed);
        w->optimize(limit,goal,mode,seconds,segment,inputs);
    }
}
