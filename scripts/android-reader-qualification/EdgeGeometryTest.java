package org.kiwix.workbench.qa012.test;

// Pure JVM regression of the actual signed-harness geometry predicate.
public final class EdgeGeometryTest {
  static void check(String name,boolean expected,boolean link,int left,int top,int right,int bottom){
    boolean actual=NativeTargetInput.admissibleBox(link,left,top,right,bottom,0,265,1080,2169);
    if(actual!=expected)throw new AssertionError(name);System.out.println("PASS "+name);
  }
  public static void main(String[] args){
    check("reported two-pixel overflow on article link",true,true,538,265,1082,788);
    check("uncontacted horizontal edge clipped",true,true,538,265,1083,788);
    check("two pixels forbidden on shell button",false,false,538,265,1082,788);
    check("uncontacted vertical edge clipped",true,true,538,264,1082,788);
    check("inside before and after",true,false,538,265,1080,788);
    check("no strictly interior pixel in clipped sliver",false,true,1079,265,1082,788);
    check("no intersection",false,true,1080,265,1082,788);
    check("empty source",false,true,540,265,540,788);
    check("links spanning both frame edges",true,true,-2,265,1082,788);
    check("links spanning all four edges",true,true,-3,240,1082,2200);
    check("left-hand rounding",true,true,-2,265,300,788);
    check("vertical sliver lacks interior",false,true,500,200,600,266);
    check("shell clipping still refused",false,false,0,264,1080,788);
  }
}
